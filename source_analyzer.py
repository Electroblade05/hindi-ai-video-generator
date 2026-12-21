import base64
import json
import re
from urllib.parse import urlparse, parse_qs

import requests


TEXT_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
VISION_MODEL = "@cf/meta/llama-3.2-11b-vision-instruct"


def _cloudflare_request(model, payload, account_id, api_token, timeout=240):
    if not account_id or not api_token:
        raise RuntimeError(
            "Cloudflare AI needs CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in Streamlit secrets."
        )
    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        + account_id.strip()
        + "/ai/run/"
        + model
    )
    response = requests.post(
        url,
        headers={
            "Authorization": "Bearer " + api_token.strip(),
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=timeout,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"Cloudflare AI request failed (HTTP {response.status_code}): "
            + response.text[:700]
        )
    data = response.json()
    if not data.get("success", True):
        raise RuntimeError(str(data.get("errors", data))[:700])
    return data.get("result", {})


def youtube_video_id(url):
    parsed = urlparse((url or "").strip())
    host = (parsed.netloc or "").lower().replace("www.", "")
    if host in ("youtu.be",):
        return parsed.path.strip("/").split("/")[0]
    if host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        if parsed.path == "/watch":
            return parse_qs(parsed.query).get("v", [""])[0]
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live"):
            return parts[1]
    raise ValueError(
        "For now, video-link analysis supports standard YouTube watch, Shorts, and youtu.be links."
    )


def fetch_youtube_transcript(url):
    video_id = youtube_video_id(url)
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        transcript = YouTubeTranscriptApi().fetch(
            video_id,
            languages=["en", "hi", "en-US", "hi-IN"],
        )
        snippets = getattr(transcript, "snippets", transcript)
        text = " ".join(
            str(getattr(item, "text", item.get("text", "") if isinstance(item, dict) else ""))
            for item in snippets
        )
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) < 80:
            raise RuntimeError("The available transcript is too short to analyse.")
        return text[:24000], video_id
    except Exception as error:
        raise RuntimeError(
            "I couldn't retrieve captions/transcript for this video. "
            "The video needs accessible captions, or you can paste its transcript into the narration fields. "
            + str(error)
        ) from error


def create_scene_plan(url, adaptation, language, scene_count, account_id, api_token):
    transcript, video_id = fetch_youtube_transcript(url)
    if adaptation == "Original explainer (same topic)":
        direction = (
            "Create a genuinely original explainer about the same central topic and factual ideas. "
            "Use a fresh narrative structure, fresh examples and new visual concepts."
        )
    else:
        direction = (
            "Create a new scene-by-scene adaptation that follows the source's broad sequence, "
            "topic progression and major beats, but write entirely new narration and visual prompts. "
            "Do not reproduce transcript wording, distinctive dialogue, or describe copying exact shots."
        )
    prompt = f"""
You are a factual video producer. Analyse this source transcript and create exactly {int(scene_count)} scenes.
Adaptation: {adaptation}
Direction: {direction}
Narration language: {language}
Rules:
- Keep factual claims faithful to the transcript; do not invent facts, quotes, statistics or dates.
- If a claim is unclear, qualify it rather than guessing.
- Narration must sound natural when spoken aloud. Hinglish means natural Hindi-English mix in Roman script.
- Each scene needs a concise visual_prompt suitable for cinematic or 2D image/video generation, without text in the image.
- Each scene needs original narration. Do not quote the transcript.
- Return ONLY valid JSON: an array of objects with keys visual_prompt and narration.
Source transcript:
{transcript}
"""
    result = _cloudflare_request(
        TEXT_MODEL,
        {
            "messages": [
                {"role": "system", "content": "Return only valid JSON. Be accurate and concise."},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": 3500,
            "temperature": 0.35,
        },
        account_id,
        api_token,
    )
    generated = result.get("response") or result.get("output") or ""
    match = re.search(r"\[\s*\{.*\}\s*\]", generated, re.S)
    if not match:
        raise RuntimeError("The AI did not return a valid scene plan. Try again or reduce the scene count.")
    try:
        scenes = json.loads(match.group(0))
    except json.JSONDecodeError as error:
        raise RuntimeError("The generated scene plan was not valid JSON.") from error
    if not isinstance(scenes, list) or len(scenes) != int(scene_count):
        raise RuntimeError("The AI returned an unexpected number of scenes. Please try again.")
    cleaned = []
    for scene in scenes:
        visual = str(scene.get("visual_prompt", "")).strip()
        narration = str(scene.get("narration", "")).strip()
        if not visual or not narration:
            raise RuntimeError("A generated scene is missing its visual prompt or narration.")
        cleaned.append({"prompt": visual, "narration": narration})
    return cleaned, video_id


def assess_uploaded_image(uploaded_file, scene_prompt, narration, account_id, api_token):
    raw = uploaded_file.getvalue()
    mime = getattr(uploaded_file, "type", None) or "image/png"
    image_data = "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")
    prompt = (
        "Assess whether this uploaded image is genuinely suitable as the main visual for this video scene. "
        "Compare the visible subject, action, setting, composition and style with the scene. "
        "Be strict: reject unrelated, misleading, low-quality, unreadable or badly mismatched images. "
        "An approximate visual match is acceptable. Return JSON only: "
        '{"suitable": true or false, "reason": "short explanation"}.\n'
        "Scene visual brief: " + scene_prompt[:1200] + "\n"
        "Narration context: " + narration[:1200]
    )
    result = _cloudflare_request(
        VISION_MODEL,
        {
            "messages": [
                {"role": "system", "content": "You are a careful visual quality reviewer."},
                {"role": "user", "content": prompt},
            ],
            "image": image_data,
            "max_tokens": 220,
            "temperature": 0.1,
        },
        account_id,
        api_token,
    )
    answer = str(result.get("response") or result.get("description") or result)
    match = re.search(r"\{.*?\}", answer, re.S)
    if not match:
        raise RuntimeError("Image analysis returned an unreadable result: " + answer[:250])
    decision = json.loads(match.group(0))
    return bool(decision.get("suitable", False)), str(decision.get("reason", "No reason supplied"))
