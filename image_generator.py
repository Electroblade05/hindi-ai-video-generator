
import os
import base64
import random
import time
from urllib.parse import quote
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image, UnidentifiedImageError


# ============================================================
# CLOUDFLARE WORKERS AI
# ============================================================

CLOUDFLARE_MODEL = "@cf/black-forest-labs/flux-1-schnell"

CLOUDFLARE_API_URL = (
    "https://api.cloudflare.com/client/v4/accounts/"
)


def get_secret(name):
    """Read a secret from environment variables or Streamlit."""

    value = os.getenv(name, "").strip()

    if value:
        return value

    try:
        import streamlit as st
        return str(st.secrets.get(name, "")).strip()
    except Exception:
        return ""


def generate_cloudflare_image(
    prompt,
    output_path,
    width,
    height,
    account_id=None,
    api_token=None,
    model=None,
    steps=4,
):
    if not prompt or not prompt.strip():
        raise ValueError("Visual prompt is empty.")

    account_id = (
        account_id or get_secret("CLOUDFLARE_ACCOUNT_ID")
    ).strip()

    api_token = (
        api_token or get_secret("CLOUDFLARE_API_TOKEN")
    ).strip()

    if not account_id:
        raise RuntimeError(
            "Missing CLOUDFLARE_ACCOUNT_ID. "
            "Add it to Streamlit Secrets."
        )

    if not api_token:
        raise RuntimeError(
            "Missing CLOUDFLARE_API_TOKEN. "
            "Add it to Streamlit Secrets."
        )

    selected_model = model or CLOUDFLARE_MODEL

    # FLUX.1 Schnell currently uses its default square output.
    # The video renderer crops this image to the requested ratio.
    enhanced_prompt = (
        prompt.strip()
        + ", high-quality composition, clear subject, "
        "sharp details, no text, no watermark, "
        "main subject centered with important details "
        "near the center of the frame"
    )

    url = (
        CLOUDFLARE_API_URL
        + account_id
        + "/ai/run/"
        + selected_model
    )

    # FLUX.1 Schnell's current Workers AI schema rejects the
    # optional "seed" field. Do not send unsupported properties.
    payload = {
        "prompt": enhanced_prompt[:2048],
        "steps": max(1, min(int(steps), 8)),
    }

    headers = {
        "Authorization": "Bearer " + api_token,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    output_directory = os.path.dirname(output_path)

    if output_directory:
        os.makedirs(output_directory, exist_ok=True)

    retryable_statuses = {408, 429, 500, 502, 503, 504}

    for attempt in range(3):
        try:
            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=(30, 240),
            )

        except requests.RequestException as error:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue

            raise RuntimeError(
                f"Cloudflare connection failed: {error}"
            ) from error

        if response.status_code == 200:
            try:
                content_type = response.headers.get(
                    "content-type", ""
                ).lower()

                if content_type.startswith("image/"):
                    image_bytes = response.content

                else:
                    data = response.json()

                    if not data.get("success", True):
                        error_details = str(data.get("errors", data))
                        if "4006" in error_details or "used up your daily free allocation" in error_details.lower():
                            raise RuntimeError(
                                "CLOUDFLARE_DAILY_QUOTA_EXHAUSTED: Cloudflare's daily Workers AI allocation is exhausted. " + error_details
                            )
                        raise RuntimeError(error_details)

                    result = data.get("result", {})
                    encoded_image = result.get("image")

                    if not encoded_image:
                        raise RuntimeError(
                            "Cloudflare returned no image. "
                            + str(data)[:500]
                        )

                    image_bytes = base64.b64decode(
                        encoded_image
                    )

                image = Image.open(
                    BytesIO(image_bytes)
                ).convert("RGB")

                image.verify()

                # Reopen after verify, then save consistently as PNG.
                image = Image.open(
                    BytesIO(image_bytes)
                ).convert("RGB")

                image.save(output_path, format="PNG")

                return output_path

            except (
                ValueError,
                KeyError,
                UnidentifiedImageError,
                OSError,
            ) as error:
                raise RuntimeError(
                    f"Cloudflare returned an invalid image: {error}"
                ) from error

        error_text = response.text[:1000].strip()

        if response.status_code in (401, 403):
            raise RuntimeError(
                "Cloudflare authentication failed. Check your "
                "CLOUDFLARE_API_TOKEN and its Workers AI permissions. "
                + error_text
            )

        if response.status_code == 404:
            raise RuntimeError(
                "Cloudflare account, endpoint, or model was not found. "
                "Check CLOUDFLARE_ACCOUNT_ID and the model name. "
                + error_text
            )

        if response.status_code == 429:
            if "4006" in error_text or "used up your daily free allocation" in error_text.lower():
                raise RuntimeError(
                    "CLOUDFLARE_DAILY_QUOTA_EXHAUSTED: Cloudflare's daily Workers AI allocation is exhausted. " + error_text
                )
            raise RuntimeError(
                "Cloudflare rate limit reached. Please wait before retrying. " + error_text
            )

        if response.status_code in retryable_statuses and attempt < 2:
            time.sleep(2 ** attempt)
            continue

        raise RuntimeError(
            f"Cloudflare image generation failed: "
            f"HTTP {response.status_code}. {error_text}"
        )

    raise RuntimeError(
        "Cloudflare image generation failed after retries."
    )


# Backward-compatible function name.
def generate_cloud_image(
    prompt,
    output_path,
    width,
    height,
    api_key=None,
    model=None,
):
    return generate_cloudflare_image(
        prompt=prompt,
        output_path=output_path,
        width=width,
        height=height,
        api_token=api_key,
        model=model,
    )


# ============================================================
# LOCAL STABLE DIFFUSION
# ============================================================

def generate_local_image(
    prompt,
    output_path,
    width,
    height,
    endpoint,
):
    if not prompt or not prompt.strip():
        raise ValueError("Visual prompt is empty.")

    if not endpoint:
        raise ValueError("Local AI endpoint is empty.")

    directory = os.path.dirname(output_path)

    if directory:
        os.makedirs(directory, exist_ok=True)

    url = endpoint.rstrip("/") + "/sdapi/v1/txt2img"

    payload = {
        "prompt": prompt.strip(),
        "negative_prompt": (
            "text, watermark, logo, blurry, low quality, "
            "distorted, duplicate, deformed"
        ),
        "width": int(width),
        "height": int(height),
        "steps": 25,
        "cfg_scale": 7,
        "batch_size": 1,
        "n_iter": 1,
    }

    try:
        response = requests.post(
            url,
            json=payload,
            timeout=600,
        )
    except requests.RequestException as error:
        raise RuntimeError(
            f"Could not connect to the configured Stable Diffusion API. For hosted Streamlit, the endpoint must be publicly reachable: {error}"
        ) from error

    if response.status_code != 200:
        raise RuntimeError(
            f"Local image generation failed: "
            f"HTTP {response.status_code}\n"
            + response.text[:1000]
        )

    try:
        data = response.json()
    except ValueError as error:
        raise RuntimeError(
            "Local AI server returned invalid JSON."
        ) from error

    images = data.get("images")

    if not images:
        raise RuntimeError(
            "Local AI server returned no image."
        )

    try:
        image_bytes = base64.b64decode(images[0])
        image = Image.open(BytesIO(image_bytes)).convert("RGB")
        image.save(output_path, format="PNG")
    except Exception as error:
        raise RuntimeError(
            f"Could not decode local AI image: {error}"
        ) from error

    return output_path


# ============================================================
# UPLOAD IMAGE
# ============================================================

def save_uploaded_image(uploaded_file, output_path):
    if uploaded_file is None:
        raise ValueError("No image was uploaded.")

    directory = os.path.dirname(output_path)

    if directory:
        os.makedirs(directory, exist_ok=True)

    try:
        image = Image.open(uploaded_file).convert("RGB")
        image.save(output_path, format="PNG")
    except Exception as error:
        raise RuntimeError(
            f"Could not process uploaded image: {error}"
        ) from error

    return output_path



# ============================================================
# MODELSCOPE IMAGE GENERATION (OPTIONAL DAILY-FREE-CREDIT FALLBACK)
# ============================================================

def generate_modelscope_image(prompt, output_path, model=None):
    """Generate an image through a configured ModelScope API-Inference model."""
    api_key = get_secret("MODELSCOPE_API_KEY")
    selected_model = (model or get_secret("MODELSCOPE_IMAGE_MODEL")).strip()

    if not api_key or not selected_model:
        raise RuntimeError(
            "ModelScope fallback is not configured. Add MODELSCOPE_API_KEY and "
            "MODELSCOPE_IMAGE_MODEL only if your selected model/account is eligible."
        )

    base_url = "https://api-inference.modelscope.ai"
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
    }

    try:
        response = requests.post(
            base_url + "/v1/images/generations",
            headers={
                **headers,
                "X-ModelScope-Async-Mode": "true",
            },
            json={
                "model": selected_model,
                "prompt": prompt.strip()[:4000],
            },
            timeout=(20, 90),
        )
        if response.status_code == 429:
            raise RuntimeError(
                "ModelScope daily/model quota or concurrency limit reached."
            )
        response.raise_for_status()
        task_id = response.json().get("task_id")
        if not task_id:
            raise RuntimeError(
                "ModelScope did not return a task_id: " + response.text[:500]
            )
    except requests.RequestException as error:
        raise RuntimeError(f"ModelScope request failed: {error}") from error
    except ValueError as error:
        raise RuntimeError("ModelScope returned invalid JSON.") from error

    task_url = base_url + "/v1/tasks/" + str(task_id)
    deadline = time.monotonic() + 240

    while time.monotonic() < deadline:
        try:
            result_response = requests.get(
                task_url,
                headers={
                    **headers,
                    "X-ModelScope-Task-Type": "image_generation",
                },
                timeout=(15, 45),
            )
            if result_response.status_code == 429:
                time.sleep(5)
                continue
            result_response.raise_for_status()
            result = result_response.json()
        except (requests.RequestException, ValueError) as error:
            raise RuntimeError(
                f"ModelScope task polling failed: {error}"
            ) from error

        task_status = str(result.get("task_status", "")).upper()
        if task_status == "SUCCEED":
            image_urls = result.get("output_images") or []
            if not image_urls:
                raise RuntimeError(
                    "ModelScope task succeeded but returned no output image."
                )
            try:
                image_response = requests.get(
                    image_urls[0],
                    timeout=(20, 90),
                )
                image_response.raise_for_status()
                image = Image.open(
                    BytesIO(image_response.content)
                ).convert("RGB")
                image.verify()
                image = Image.open(
                    BytesIO(image_response.content)
                ).convert("RGB")
                os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
                image.save(output_path, format="PNG")
                return output_path
            except (requests.RequestException, OSError, UnidentifiedImageError) as error:
                raise RuntimeError(
                    f"Could not download or decode the ModelScope image: {error}"
                ) from error

        if task_status == "FAILED":
            raise RuntimeError(
                "ModelScope image task failed: " + str(result)[:700]
            )

        time.sleep(4)

    raise RuntimeError("ModelScope image generation timed out after 240 seconds.")



# ============================================================
# POLLINATIONS CLASSIC IMAGE GENERATION (KEYLESS, RATE-LIMITED FALLBACK)
# ============================================================

_POLLINATIONS_NEXT_ALLOWED_AT = 0.0


def generate_pollinations_image(prompt, output_path, width, height):
    """Use Pollinations' classic public image endpoint as a keyless fallback.

    The classic endpoint is rate-limited to roughly one image per 45 seconds
    per IP. Skip during cooldown rather than blocking a multi-scene render.
    """
    global _POLLINATIONS_NEXT_ALLOWED_AT

    if not prompt or not prompt.strip():
        raise ValueError("Visual prompt is empty.")
    if time.monotonic() < _POLLINATIONS_NEXT_ALLOWED_AT:
        raise RuntimeError(
            "Pollinations keyless endpoint is in its 45-second per-IP cooldown; "
            "continuing to the next provider."
        )

    url = "https://image.pollinations.ai/prompt/" + quote(prompt.strip()[:1800], safe="")
    params = {
        "width": max(256, min(int(width), 1024)),
        "height": max(256, min(int(height), 1024)),
        "nologo": "true",
    }
    headers = {"User-Agent": "NovaTrailVideoGenerator/1.0"}
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    try:
        response = requests.get(url, params=params, headers=headers, timeout=(25, 180))
        if response.status_code == 429:
            _POLLINATIONS_NEXT_ALLOWED_AT = time.monotonic() + 45
            raise RuntimeError(
                "Pollinations keyless image limit reached (about one image per 45 seconds per IP)."
            )
        response.raise_for_status()
        image_bytes = response.content
        image = Image.open(BytesIO(image_bytes))
        image.verify()
        image = Image.open(BytesIO(image_bytes)).convert("RGB")
        image.save(output_path, format="PNG")
        _POLLINATIONS_NEXT_ALLOWED_AT = time.monotonic() + 45
        return output_path
    except (requests.RequestException, OSError, UnidentifiedImageError) as error:
        raise RuntimeError(f"Pollinations image generation failed: {error}") from error

# ============================================================
# AI HORDE IMAGE GENERATION (FREE COMMUNITY WORKER POOL)
# ============================================================

def generate_ai_horde_image(prompt, output_path, width, height):
    """Generate one safe image using AI Horde's volunteer worker network."""
    api_key = get_secret("AI_HORDE_API_KEY") or "0000000000"
    base_url = "https://aihorde.net/api"
    headers = {
        "apikey": api_key,
        "Client-Agent": "NovaTrail:1.0:github.com/Electroblade05/hindi-ai-video-generator",
        "Content-Type": "application/json",
    }

    # AI Horde accepts dimensions in 64-pixel increments. Keep the requested
    # aspect ratio while limiting the longest side to 1024 for queue efficiency.
    scale = min(1024.0 / max(int(width), int(height)), 1.0)
    out_width = max(256, int(round((int(width) * scale) / 64.0) * 64))
    out_height = max(256, int(round((int(height) * scale) / 64.0) * 64))
    out_width = min(out_width, 1024)
    out_height = min(out_height, 1024)

    payload = {
        "prompt": prompt.strip()[:1800],
        "params": {
            "width": out_width,
            "height": out_height,
            "steps": 20,
            "n": 1,
            "cfg_scale": 7,
            "sampler_name": "k_euler",
        },
        "nsfw": False,
        "censor_nsfw": True,
        "r2": True,
        "shared": False,
        "replacement_filter": True,
        "slow_workers": True,
        "dry_run": False,
    }

    try:
        response = requests.post(
            base_url + "/v2/generate/async",
            headers=headers,
            json=payload,
            timeout=(20, 60),
        )
        response.raise_for_status()
        request_id = response.json().get("id")
        if not request_id:
            raise RuntimeError(
                "AI Horde did not return a generation request ID: "
                + response.text[:500]
            )
    except (requests.RequestException, ValueError) as error:
        raise RuntimeError(f"AI Horde submission failed: {error}") from error

    deadline = time.monotonic() + 360
    check_url = base_url + "/v2/generate/check/" + str(request_id)

    while time.monotonic() < deadline:
        try:
            check_response = requests.get(
                check_url,
                headers=headers,
                timeout=(15, 30),
            )
            check_response.raise_for_status()
            check_data = check_response.json()
        except (requests.RequestException, ValueError) as error:
            raise RuntimeError(f"AI Horde status check failed: {error}") from error

        if check_data.get("faulted"):
            raise RuntimeError(
                "AI Horde worker pool faulted this generation request."
            )

        if check_data.get("done"):
            break

        time.sleep(3)
    else:
        try:
            requests.delete(
                base_url + "/v2/generate/status/" + str(request_id),
                headers=headers,
                timeout=(10, 20),
            )
        except requests.RequestException:
            pass
        raise RuntimeError(
            "AI Horde queue timed out after 6 minutes. Anonymous requests "
            "have the lowest queue priority; another provider will be tried."
        )

    try:
        status_response = requests.get(
            base_url + "/v2/generate/status/" + str(request_id),
            headers=headers,
            timeout=(15, 45),
        )
        status_response.raise_for_status()
        status_data = status_response.json()
    except (requests.RequestException, ValueError) as error:
        raise RuntimeError(f"AI Horde result retrieval failed: {error}") from error

    if status_data.get("faulted"):
        raise RuntimeError("AI Horde reported a failed generation.")

    generations = status_data.get("generations") or []
    if not generations or not generations[0].get("img"):
        raise RuntimeError(
            "AI Horde completed without returning an image URL."
        )

    try:
        image_response = requests.get(
            generations[0]["img"],
            timeout=(20, 90),
        )
        image_response.raise_for_status()
        image_bytes = image_response.content
        image = Image.open(BytesIO(image_bytes)).convert("RGB")
        image.verify()
        image = Image.open(BytesIO(image_bytes)).convert("RGB")
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        image.save(output_path, format="PNG")
    except (requests.RequestException, OSError, UnidentifiedImageError) as error:
        raise RuntimeError(f"Could not download or decode AI Horde image: {error}") from error

    return output_path


# ============================================================
# UNIVERSAL IMAGE FUNCTION
# ============================================================

def generate_scene_image(
    mode,
    prompt,
    output_path,
    width,
    height,
    uploaded_file=None,
    local_endpoint=None,
    api_key=None,
):
    if mode in (
        "Cloudflare Workers AI",
        "Free Cloud",
    ):
        failures = []
        try:
            return generate_cloudflare_image(
                prompt=prompt,
                output_path=output_path,
                width=width,
                height=height,
                api_token=api_key,
            )
        except Exception as error:
            failures.append("Cloudflare: " + str(error))

        # ModelScope is optional: only activated when a token and a text-to-image
        # API-Inference model ID are configured in the app's private secrets.
        if get_secret("MODELSCOPE_API_KEY") and get_secret("MODELSCOPE_IMAGE_MODEL"):
            try:
                return generate_modelscope_image(
                    prompt=prompt,
                    output_path=output_path,
                )
            except Exception as error:
                failures.append("ModelScope: " + str(error))

        # Pollinations Classic is a keyless, rate-limited fallback.
        # It is attempted before AI Horde, whose anonymous endpoint may reject
        # requests with HTTP 403 depending on current access policy.
        try:
            return generate_pollinations_image(
                prompt=prompt,
                output_path=output_path,
                width=width,
                height=height,
            )
        except Exception as error:
            failures.append("Pollinations: " + str(error))

        # AI Horde is a free community worker pool. Anonymous access is
        # supported, but its queue priority and generation time are variable.
        try:
            return generate_ai_horde_image(
                prompt=prompt,
                output_path=output_path,
                width=width,
                height=height,
            )
        except Exception as error:
            failures.append("AI Horde: " + str(error))

        # A public Stable Diffusion endpoint can be an additional independent
        # provider. A phone/PC localhost address is not reachable by hosted apps.
        if local_endpoint:
            try:
                return generate_local_image(
                    prompt=prompt,
                    output_path=output_path,
                    width=width,
                    height=height,
                    endpoint=local_endpoint,
                )
            except Exception as error:
                failures.append("Stable Diffusion endpoint: " + str(error))

        raise RuntimeError(
            "All configured AI image providers failed. The app should now use "
            "its stock-media fallback where available. " + " | ".join(failures)
        )

    elif mode in ("Local AI", "Remote Stable Diffusion API"):
        failures = []
        try:
            return generate_local_image(
                prompt=prompt,
                output_path=output_path,
                width=width,
                height=height,
                endpoint=local_endpoint,
            )
        except Exception as error:
            failures.append("Stable Diffusion endpoint: " + str(error))

        if get_secret("MODELSCOPE_API_KEY") and get_secret("MODELSCOPE_IMAGE_MODEL"):
            try:
                return generate_modelscope_image(
                    prompt=prompt,
                    output_path=output_path,
                )
            except Exception as error:
                failures.append("ModelScope: " + str(error))

        try:
            return generate_pollinations_image(
                prompt=prompt,
                output_path=output_path,
                width=width,
                height=height,
            )
        except Exception as error:
            failures.append("Pollinations: " + str(error))

        try:
            return generate_ai_horde_image(
                prompt=prompt,
                output_path=output_path,
                width=width,
                height=height,
            )
        except Exception as error:
            failures.append("AI Horde: " + str(error))

        raise RuntimeError(
            "All configured AI image providers failed. " + " | ".join(failures)
        )

    elif mode == "Upload Image":
        return save_uploaded_image(
            uploaded_file=uploaded_file,
            output_path=output_path,
        )

    else:
        raise ValueError(
            f"Unknown image generation mode: {mode}"
    )
