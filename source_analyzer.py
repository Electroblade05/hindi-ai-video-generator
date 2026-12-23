import base64
import html
import json
import re
from urllib.parse import urlparse, parse_qs

import requests


TEXT_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
VISION_MODEL = "@cf/meta/llama-3.2-11b-vision-instruct"
YOUTUBE_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NovaTrail/1.0)"}


def _cloudflare_request(model, payload, account_id, api_token, timeout=90):
    if not account_id or not api_token:
        raise RuntimeError("Cloudflare AI needs CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in Streamlit secrets.")
    url = "https://api.cloudflare.com/client/v4/accounts/" + account_id.strip() + "/ai/run/" + model
    response = requests.post(url, headers={"Authorization": "Bearer " + api_token.strip(), "Content-Type": "application/json"}, json=payload, timeout=timeout)
    if response.status_code != 200:
        raise RuntimeError(f"Cloudflare AI request failed (HTTP {response.status_code}): " + response.text[:700])
    data = response.json()
    if not data.get("success", True):
        raise RuntimeError(str(data.get("errors", data))[:700])
    return data.get("result", {})


def youtube_video_id(url):
    parsed = urlparse((url or "").strip())
    host = (parsed.netloc or "").lower().replace("www.", "")
    if host == "youtu.be":
        return parsed.path.strip("/").split("/")[0]
    if host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        if parsed.path == "/watch":
            return parse_qs(parsed.query).get("v", [""])[0]
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live"):
            return parts[1]
    raise ValueError("For now, video-link analysis supports standard YouTube watch, Shorts, and youtu.be links.")


def _clean_metadata(value):
    value = html.unescape(str(value or ""))
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def fetch_youtube_metadata(url, video_id=None):
    video_id = video_id or youtube_video_id(url)
    canonical = "https://www.youtube.com/watch?v=" + video_id
    response = requests.get(canonical, headers=YOUTUBE_HEADERS, timeout=12)
    response.raise_for_status()
    page = response.text[:4_000_000]
    def meta(*names):
        for name in names:
            pattern = r'<meta[^>]+(?:property|name)=["\']' + re.escape(name) + r'["\'][^>]+content=["\'](.*?)["\']'
            match = re.search(pattern, page, re.I | re.S)
            if not match:
                pattern = r'<meta[^>]+content=["\'](.*?)["\'][^>]+(?:property|name)=["\']' + re.escape(name) + r'["\']'
                match = re.search(pattern, page, re.I | re.S)
            if match:
                return _clean_metadata(match.group(1))
        return ""
    title = meta("og:title", "twitter:title")
    description = meta("og:description", "description", "twitter:description")
    if not title:
        raise RuntimeError("YouTube did not expose public video metadata for this link.")
    return {"title": title[:500], "description": description[:5000], "video_id": video_id}


def fetch_youtube_transcript(url):
    video_id = youtube_video_id(url)
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        transcript = YouTubeTranscriptApi().fetch(video_id, languages=["en", "hi", "en-US", "hi-IN"])
        snippets = getattr(transcript, "snippets", transcript)
        text = " ".join(str(getattr(item, "text", item.get("text", "") if isinstance(item, dict) else "")) for item in snippets)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) < 80:
            raise RuntimeError("The available transcript is too short to analyse.")
        return text[:24000], video_id
    except Exception as error:
        raise RuntimeError("I couldn't retrieve captions/transcript for this video. " + str(error)) from error


def split_narration_into_scenes(narration, scene_count):
    narration = re.sub(r"\s+", " ", str(narration or "")).strip()
    if len(narration) < 20:
        raise ValueError("The narration is too short. Add a little more detail.")
    count = max(1, min(int(scene_count), 30))
    sentences = [p.strip() for p in re.split(r"(?<=[.!?।])\s+", narration) if p.strip()]
    if len(narration.split()) < count:
        raise ValueError(f"Your narration has {len(narration.split())} words but you selected {count} scenes. Add more narration or reduce the scene count.")
    if len(sentences) >= count:
        segments, cursor = [], 0
        for i in range(count):
            remaining = count - i
            if remaining == 1:
                selected = sentences[cursor:]
            else:
                target = sum(len(x.split()) for x in sentences[cursor:]) / remaining
                selected, words = [], 0
                while cursor < len(sentences) - (remaining - 1):
                    nxt = sentences[cursor]
                    if selected and abs(words - target) <= abs(words + len(nxt.split()) - target):
                        break
                    selected.append(nxt); words += len(nxt.split()); cursor += 1
                    if words >= target: break
            if not selected:
                selected = [sentences[cursor]]; cursor += 1
            segments.append(" ".join(selected))
    else:
        words = narration.split()
        segments = [" ".join(words[round(i*len(words)/count):round((i+1)*len(words)/count)]) for i in range(count)]
    return [x for x in segments if x]


def create_visual_scene_plan(narration, visual_direction, language, scene_count, account_id, api_token):
    narration = re.sub(r"\s+", " ", str(narration or "")).strip()
    if len(narration) < 20 or not str(visual_direction or "").strip():
        raise ValueError("Add a complete narration and an overall visual direction.")
    segments = split_narration_into_scenes(narration, scene_count)
    prompt = f"""Create exactly {len(segments)} distinct visual prompts for these narration segments.
Language: {language}
Overall visual direction: {visual_direction}
Each prompt must directly illustrate its segment, maintain consistent art direction, be factually accurate, and contain no text, labels, captions, logos or watermark.
Return ONLY JSON array objects with key visual_prompt.
""" + "\n".join(f"SCENE {i+1}: {s}" for i, s in enumerate(segments))
    result = _cloudflare_request(TEXT_MODEL, {"messages":[{"role":"system","content":"Return only valid JSON."},{"role":"user","content":prompt}],"max_tokens":3500,"temperature":0.3}, account_id, api_token)
    generated = result.get("response") or result.get("output") or ""
    match = re.search(r"\[\s*\{.*\}\s*\]", generated, re.S)
    if not match: raise RuntimeError("The AI did not return a valid visual scene plan.")
    visuals = json.loads(match.group(0))
    if not isinstance(visuals, list) or len(visuals) != len(segments): raise RuntimeError("The AI returned an unexpected number of visual scenes.")
    return [{"prompt": str(v.get("visual_prompt","")).strip(), "narration": segments[i]} for i,v in enumerate(visuals)]


def create_scene_plan(url, adaptation, language, scene_count, account_id, api_token):
    video_id = youtube_video_id(url)
    source_kind = "transcript"
    try:
        transcript, _ = fetch_youtube_transcript(url)
        transcript = transcript[:14000]  # Keep prompts compact for faster, more reliable inference.
        source_material = "FULL VIDEO TRANSCRIPT (available captions):\n" + transcript
        confidence_note = "Use the transcript as the source of factual details."
    except Exception as transcript_error:
        try:
            metadata = fetch_youtube_metadata(url, video_id)
        except Exception as metadata_error:
            raise RuntimeError(
                "YouTube transcript retrieval was blocked or unavailable, and public video metadata could not be retrieved either. "
                "Paste the transcript into the narration field or enter the topic manually. "
                f"Transcript status: {str(transcript_error)[:300]} Metadata status: {str(metadata_error)[:300]}"
            ) from metadata_error
        source_kind = "public_metadata_only"
        source_material = "PUBLIC YOUTUBE METADATA ONLY — NOT A TRANSCRIPT.\nTitle: " + metadata["title"] + "\nDescription: " + (metadata["description"] or "(No public description available)")
        confidence_note = (
            "IMPORTANT: Full captions were unavailable. Base the video only on the public title/description. "
            "Do not claim to have watched or verified the full source video. Do not invent specific details, quotes, dates or statistics. "
            "Keep uncertain details qualified and make a focused topic explainer from what the metadata supports."
        )
    if adaptation == "Original explainer (same topic)":
        direction = "Create a genuinely original explainer about the same central topic, with a fresh narrative structure, examples and visual concepts."
    else:
        direction = "Create a new high-level adaptation of the source's broad topic progression. Do not reproduce transcript wording, distinctive dialogue or exact shots."
    prompt = f"""You are a careful factual video producer. Create exactly {int(scene_count)} scenes.
Adaptation: {adaptation}
Direction: {direction}
Narration language: {language}. Hinglish must be natural Hindi-English in Roman script.
{confidence_note}
Rules: narration must sound natural when spoken; each scene needs original narration and a concise matching visual_prompt; visuals must not contain text; do not fabricate factual claims.
Return ONLY valid JSON array with keys visual_prompt and narration.
Source material:
{source_material}
"""
    result = _cloudflare_request(TEXT_MODEL, {"messages":[{"role":"system","content":"Return only valid JSON. Be factual and conservative."},{"role":"user","content":prompt}],"max_tokens":min(4500, max(1800, int(scene_count) * 350 + 400)),"temperature":0.3}, account_id, api_token)
    generated = result.get("response") or result.get("output") or ""
    match = re.search(r"\[\s*\{.*\}\s*\]", generated, re.S)
    if not match: raise RuntimeError("The AI did not return a valid scene plan. Try again or reduce the scene count.")
    scenes = json.loads(match.group(0))
    if not isinstance(scenes, list) or len(scenes) != int(scene_count): raise RuntimeError("The AI returned an unexpected number of scenes.")
    cleaned = []
    for index, scene in enumerate(scenes):
        visual, narration = str(scene.get("visual_prompt","")).strip(), str(scene.get("narration","")).strip()
        if not visual or not narration: raise RuntimeError(f"Scene {index+1} is missing its visual prompt or narration.")
        cleaned.append({"prompt":visual,"narration":narration})
    return cleaned, video_id


def assess_uploaded_image(uploaded_file, scene_prompt, narration, account_id, api_token):
    raw = uploaded_file.getvalue()
    mime = getattr(uploaded_file, "type", None) or "image/png"
    image_data = "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")
    prompt = ("Assess whether this uploaded image is genuinely suitable for this video scene. Compare subject, action, setting and style. Be strict. Return JSON only: "
              '{"suitable": true or false, "reason": "short explanation"}.\nScene: ' + scene_prompt[:1200] + "\nNarration: " + narration[:1200])
    result = _cloudflare_request(VISION_MODEL, {"messages":[{"role":"system","content":"You are a careful visual quality reviewer."},{"role":"user","content":prompt}],"image":image_data,"max_tokens":220,"temperature":0.1}, account_id, api_token)
    answer = str(result.get("response") or result.get("description") or result)
    match = re.search(r"\{.*?\}", answer, re.S)
    if not match: raise RuntimeError("Image analysis returned an unreadable result: " + answer[:250])
    decision = json.loads(match.group(0))
    return bool(decision.get("suitable",False)), str(decision.get("reason","No reason supplied"))
