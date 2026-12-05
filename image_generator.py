import os
import base64
import time
import urllib.parse
from io import BytesIO

import requests
from PIL import Image, UnidentifiedImageError


# ============================================================
# CLOUD IMAGE GENERATION
# ============================================================

POLLINATIONS_IMAGE_URL = "https://gen.pollinations.ai/image/"


def generate_cloud_image(
    prompt,
    output_path,
    width,
    height,
    api_key=None,
    model=None,
):
    if not prompt or not prompt.strip():
        raise ValueError("Visual prompt is empty.")

    directory = os.path.dirname(output_path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    enhanced_prompt = (
        prompt.strip()
        + ", cinematic composition, high detail, realistic lighting, "
        "professional film frame, sharp details, no text, no watermark"
    )

    encoded_prompt = urllib.parse.quote(enhanced_prompt, safe="")
    url = POLLINATIONS_IMAGE_URL + encoded_prompt

    secret = (
        api_key or os.getenv("POLLINATIONS_API_KEY", "")
    ).strip()

    params = {
        "width": int(width),
        "height": int(height),
        "nologo": "true",
    }

    selected_model = (
        model or os.getenv("POLLINATIONS_IMAGE_MODEL", "")
    ).strip()

    if selected_model:
        params["model"] = selected_model

    headers = {"Accept": "image/*"}

    if secret:
        headers["Authorization"] = "Bearer " + secret

    retryable_statuses = {408, 429, 500, 502, 503, 504}

    for attempt in range(3):
        try:
            response = requests.get(
                url,
                params=params,
                headers=headers,
                timeout=(20, 240),
            )
        except requests.RequestException as error:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue

            raise RuntimeError(
                f"Image service connection failed: {error}"
            ) from error

        if response.status_code == 200:
            content_type = response.headers.get(
                "content-type", ""
            ).lower()

            if not content_type.startswith("image/"):
                raise RuntimeError(
                    "Image service returned something other than an image. "
                    f"Content type: {content_type}"
                )

            try:
                image = Image.open(BytesIO(response.content))
                image.verify()
            except (UnidentifiedImageError, OSError) as error:
                raise RuntimeError(
                    "The generated image is invalid or corrupted."
                ) from error

            with open(output_path, "wb") as output_file:
                output_file.write(response.content)

            return output_path

        error_text = response.text[:700].strip()

        if response.status_code in (401, 403):
            raise RuntimeError(
                "Pollinations authentication failed. Check your "
                "POLLINATIONS_API_KEY secret. "
                + error_text
            )

        if response.status_code == 402:
            raise RuntimeError(
                "The image service rejected the request because "
                "the account may not have sufficient available credits. "
                + error_text
            )

        if response.status_code == 404:
            raise RuntimeError(
                "Image endpoint or requested model was not found (404). "
                "Check the API endpoint and model settings. "
                + error_text
            )

        if response.status_code in retryable_statuses and attempt < 2:
            time.sleep(2 ** attempt)
            continue

        raise RuntimeError(
            f"Cloud image generation failed: HTTP "
            f"{response.status_code}. {error_text}"
        )

    raise RuntimeError("Image generation failed after multiple attempts.")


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
            f"Could not connect to local AI server: {error}"
        ) from error

    if response.status_code != 200:
        raise RuntimeError(
            f"Local image generation failed: HTTP "
            f"{response.status_code}\n{response.text[:1000]}"
        )

    try:
        data = response.json()
    except ValueError as error:
        raise RuntimeError(
            "Local AI server returned invalid JSON."
        ) from error

    images = data.get("images")

    if not images:
        raise RuntimeError("Local AI server returned no image.")

    try:
        image_bytes = base64.b64decode(images[0])
        image = Image.open(BytesIO(image_bytes))
        image.verify()
    except Exception as error:
        raise RuntimeError(
            f"Could not decode local AI image: {error}"
        ) from error

    with open(output_path, "wb") as output_file:
        output_file.write(image_bytes)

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
        image.save(output_path, "PNG")
    except Exception as error:
        raise RuntimeError(
            f"Could not process uploaded image: {error}"
        ) from error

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
    if mode == "Free Cloud":
        return generate_cloud_image(
            prompt=prompt,
            output_path=output_path,
            width=width,
            height=height,
            api_key=api_key,
        )

    elif mode == "Local AI":
        return generate_local_image(
            prompt=prompt,
            output_path=output_path,
            width=width,
            height=height,
            endpoint=local_endpoint,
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
    
