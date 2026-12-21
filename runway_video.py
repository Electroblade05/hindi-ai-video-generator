import os
import time
import requests


API_BASE = "https://api.dev.runwayml.com/v1"
API_VERSION = "2024-11-06"


def generate_runway_video(prompt, output_path, api_key, width, height, duration=5, model="kling3.0_standard"):
    """Generate a real text-to-video clip through Runway Dev and download it."""
    if not api_key:
        raise ValueError("Runway API key is missing. Add RUNWAYML_API_SECRET to Streamlit secrets.")
    if not prompt or not prompt.strip():
        raise ValueError("AI video prompt is empty.")

    duration = max(5, min(15, int(duration)))
    ratio = "720:1280" if height > width else "1280:720"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "X-Runway-Version": API_VERSION,
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "promptText": prompt.strip()[:1800],
        "ratio": ratio,
        "duration": duration,
        "audio": False,
    }

    try:
        response = requests.post(
            f"{API_BASE}/text_to_video",
            headers=headers,
            json=payload,
            timeout=90,
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"Could not reach Runway video API: {exc}") from exc

    if response.status_code not in (200, 201):
        raise RuntimeError(
            f"Runway rejected the video request (HTTP {response.status_code}): "
            + response.text[:1600]
        )

    try:
        task_id = response.json().get("id")
    except ValueError as exc:
        raise RuntimeError("Runway returned invalid task JSON.") from exc
    if not task_id:
        raise RuntimeError("Runway response did not include a task ID.")

    deadline = time.time() + 1800
    task = {}
    while time.time() < deadline:
        time.sleep(5)
        try:
            poll = requests.get(
                f"{API_BASE}/tasks/{task_id}",
                headers=headers,
                timeout=45,
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"Could not check Runway task status: {exc}") from exc

        if poll.status_code != 200:
            raise RuntimeError(
                f"Runway task status request failed (HTTP {poll.status_code}): "
                + poll.text[:1200]
            )

        task = poll.json()
        status = task.get("status")
        if status == "SUCCEEDED":
            break
        if status in ("FAILED", "CANCELED"):
            raise RuntimeError(
                "Runway video generation " + status.lower() + ": "
                + str(task.get("failure") or task.get("failureCode") or task)[:1600]
            )
    else:
        raise TimeoutError("Runway video generation timed out after 30 minutes.")

    outputs = task.get("output") or []
    if not outputs or not isinstance(outputs[0], str):
        raise RuntimeError("Runway completed but returned no downloadable video URL.")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    try:
        media = requests.get(outputs[0], stream=True, timeout=180)
        media.raise_for_status()
        with open(output_path, "wb") as target:
            for chunk in media.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    target.write(chunk)
    except requests.RequestException as exc:
        raise RuntimeError(f"Could not download generated Runway clip: {exc}") from exc

    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Runway video download was empty.")
    return output_path
