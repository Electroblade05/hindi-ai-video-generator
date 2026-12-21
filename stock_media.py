import os
import requests


IMAGE_API = "https://pixabay.com/api/"
VIDEO_API = "https://pixabay.com/api/videos/"


def search_pixabay(query, api_key, media_type="video", exclude_ids=None):
    """Search Pixabay's API for one scene's stock video or image."""
    if not api_key:
        raise ValueError("Pixabay API key is missing. Add PIXABAY_API_KEY to Streamlit secrets.")
    clean_query = " ".join((query or "").split())[:100]
    if not clean_query:
        raise ValueError("Stock media search query is empty.")

    endpoint = VIDEO_API if media_type == "video" else IMAGE_API
    params = {
        "key": api_key,
        "q": clean_query,
        "safesearch": "true",
        "per_page": 20,
        "order": "popular",
    }
    if media_type == "image":
        params["image_type"] = "photo"
    try:
        response = requests.get(endpoint, params=params, timeout=45)
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as exc:
        raise RuntimeError(f"Pixabay {media_type} search failed: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError("Pixabay returned invalid JSON.") from exc

    hits = data.get("hits") or []
    if not hits:
        return None
    excluded = {str(item) for item in (exclude_ids or [])}
    # Pick the first result not already used elsewhere in this video.
    hit = next((item for item in hits if str(item.get("id")) not in excluded), None)
    if hit is None:
        return None

    if media_type == "video":
        variants = hit.get("videos") or {}
        selected = variants.get("medium") or variants.get("small") or variants.get("tiny") or {}
        url = selected.get("url")
    else:
        url = hit.get("largeImageURL") or hit.get("webformatURL")

    if not url:
        return None

    return {
        "url": url,
        "page_url": hit.get("pageURL", "https://pixabay.com/"),
        "creator": hit.get("user", "Pixabay contributor"),
        "id": hit.get("id"),
        "tags": hit.get("tags", ""),
        "media_type": media_type,
    }


def download_stock_media(asset, output_path):
    if not asset or not asset.get("url"):
        raise ValueError("No stock media asset was selected.")
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    try:
        response = requests.get(asset["url"], stream=True, timeout=180)
        response.raise_for_status()
        with open(output_path, "wb") as target:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    target.write(chunk)
    except requests.RequestException as exc:
        raise RuntimeError(f"Could not download Pixabay media: {exc}") from exc
    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Downloaded Pixabay media file is empty.")
    return output_path
