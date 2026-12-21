import os
import requests
from urllib.parse import quote

IMAGE_API = "https://pixabay.com/api/"
VIDEO_API = "https://pixabay.com/api/videos/"
NASA_SEARCH_API = "https://images-api.nasa.gov/search"
WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
UNSPLASH_API = "https://api.unsplash.com/search/photos"
PEXELS_API = "https://api.pexels.com/v1/search"
PEXELS_VIDEO_API = "https://api.pexels.com/v1/videos/search"


def _clean_query(query):
    clean = " ".join((query or "").split())[:180]
    if not clean:
        raise ValueError("Stock image search query is empty.")
    return clean


def search_pixabay(query, api_key, media_type="video", exclude_ids=None):
    """Search Pixabay's API for one scene's stock video or image."""
    if not api_key:
        raise ValueError("Pixabay API key is missing. Add PIXABAY_API_KEY to Streamlit secrets.")
    clean_query = _clean_query(query)[:100]
    endpoint = VIDEO_API if media_type == "video" else IMAGE_API
    params = {"key": api_key, "q": clean_query, "safesearch": "true",
              "per_page": 20, "order": "popular"}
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
    excluded = {str(item) for item in (exclude_ids or [])}
    hit = next((item for item in hits if str(item.get("id")) not in excluded), None)
    if not hit:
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
        "url": url, "page_url": hit.get("pageURL", "https://pixabay.com/"),
        "creator": hit.get("user", "Pixabay contributor"), "id": hit.get("id"),
        "tags": hit.get("tags", ""), "media_type": media_type, "provider": "Pixabay",
        "attribution": f"{'Video' if media_type == 'video' else 'Image'} by {hit.get('user', 'Pixabay contributor')} on Pixabay",
    }


def search_nasa_image(query, exclude_ids=None):
    """Search NASA's public Images API and resolve a downloadable image asset."""
    clean = _clean_query(query)
    try:
        response = requests.get(
            NASA_SEARCH_API,
            params={"q": clean, "media_type": "image", "page_size": 30},
            timeout=45,
        )
        response.raise_for_status()
        items = response.json().get("collection", {}).get("items", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"NASA image search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for item in items:
        data = (item.get("data") or [{}])[0]
        nasa_id = str(data.get("nasa_id", ""))
        if not nasa_id or nasa_id in excluded:
            continue
        try:
            asset_response = requests.get(
                f"https://images-api.nasa.gov/asset/{quote(nasa_id)}", timeout=30
            )
            asset_response.raise_for_status()
            files = asset_response.json()
        except (requests.RequestException, ValueError):
            continue
        image_urls = [
            value for value in files if isinstance(value, str)
            and value.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp"))
            and "~thumb" not in value.lower()
        ]
        if not image_urls:
            continue
        # Prefer the largest/original asset where NASA exposes one.
        url = next((u for u in image_urls if "~orig" in u.lower()), image_urls[0])
        title = data.get("title", "NASA image")
        return {
            "url": url,
            "page_url": f"https://images.nasa.gov/details/{quote(nasa_id)}",
            "creator": data.get("photographer") or data.get("center") or "NASA",
            "id": nasa_id, "tags": title, "media_type": "image",
            "provider": "NASA",
            "attribution": f"Image: {title} — NASA ({data.get('center', 'NASA')})",
        }
    return None


def search_wikimedia_image(query, exclude_ids=None):
    """Search Wikimedia Commons and preserve per-file licence/author metadata."""
    clean = _clean_query(query)
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"filetype:bitmap {clean}", "gsrnamespace": 6,
        "gsrlimit": 30, "prop": "imageinfo", "iiprop": "url|extmetadata",
        "iiurlwidth": 2200,
    }
    headers = {"User-Agent": "NovaTrailVideoGenerator/1.0 (educational video app)"}
    try:
        response = requests.get(WIKIMEDIA_API, params=params, headers=headers, timeout=45)
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", {})
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Wikimedia Commons search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for page in pages.values():
        page_id = str(page.get("pageid", ""))
        if not page_id or page_id in excluded:
            continue
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url")
        if not url:
            continue
        meta = info.get("extmetadata") or {}
        def meta_value(key, fallback=""):
            return (meta.get(key) or {}).get("value", fallback)
        artist = meta_value("Artist", "Wikimedia Commons contributor")
        licence = meta_value("LicenseShortName", "See file page")
        licence_url = meta_value("LicenseUrl", "")
        title = page.get("title", "Wikimedia Commons image")
        return {
            "url": url, "page_url": "https://commons.wikimedia.org/?curid=" + page_id,
            "creator": artist, "id": page_id, "tags": title,
            "media_type": "image", "provider": "Wikimedia Commons",
            "licence": licence, "licence_url": licence_url,
            "attribution": f"{title} — {artist}; licence: {licence}",
        }
    return None


def search_unsplash_image(query, access_key, exclude_ids=None):
    """Search Unsplash; API access key is optional but required to enable this provider."""
    if not access_key:
        return None
    try:
        response = requests.get(
            UNSPLASH_API,
            params={"query": _clean_query(query), "per_page": 30, "content_filter": "high"},
            headers={"Authorization": "Client-ID " + access_key.strip(),
                     "Accept-Version": "v1"},
            timeout=45,
        )
        response.raise_for_status()
        results = response.json().get("results", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Unsplash image search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for photo in results:
        photo_id = str(photo.get("id", ""))
        if not photo_id or photo_id in excluded:
            continue
        user = photo.get("user") or {}
        urls = photo.get("urls") or {}
        url = urls.get("regular") or urls.get("full")
        if not url:
            continue
        # Notify Unsplash's download endpoint as required by its API guidelines.
        download_location = (photo.get("links") or {}).get("download_location")
        if download_location:
            try:
                requests.get(
                    download_location,
                    headers={"Authorization": "Client-ID " + access_key.strip()},
                    timeout=20,
                )
            except requests.RequestException:
                pass
        profile = (user.get("links") or {}).get("html", "https://unsplash.com")
        return {
            "url": url, "page_url": (photo.get("links") or {}).get("html", "https://unsplash.com"),
            "creator": user.get("name", "Unsplash photographer"), "id": photo_id,
            "tags": photo.get("alt_description") or "Unsplash photo",
            "media_type": "image", "provider": "Unsplash",
            "attribution": f"Photo by {user.get('name', 'Unsplash photographer')} on Unsplash — {profile}",
        }
    return None


def search_pexels_image(query, api_key, exclude_ids=None):
    """Search Pexels; requires an existing Pexels API key."""
    if not api_key:
        return None
    try:
        response = requests.get(
            PEXELS_API,
            params={"query": _clean_query(query), "per_page": 30, "orientation": "portrait"},
            headers={"Authorization": api_key.strip()},
            timeout=45,
        )
        response.raise_for_status()
        photos = response.json().get("photos", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Pexels image search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for photo in photos:
        photo_id = str(photo.get("id", ""))
        if not photo_id or photo_id in excluded:
            continue
        src = photo.get("src") or {}
        url = src.get("large2x") or src.get("large") or src.get("original")
        if not url:
            continue
        photographer = photo.get("photographer", "Pexels contributor")
        return {
            "url": url, "page_url": photo.get("url", "https://www.pexels.com/"),
            "creator": photographer, "id": photo_id,
            "tags": photo.get("alt") or "Pexels photo",
            "media_type": "image", "provider": "Pexels",
            "attribution": f"Photo by {photographer} on Pexels",
        }
    return None


def search_all_stock_images(query, pixabay_api_key=None, unsplash_access_key=None,
                            pexels_api_key=None, exclude_ids=None):
    """Try every configured image provider in order; return the first unused match."""
    providers = [
        ("NASA", lambda: search_nasa_image(query, exclude_ids)),
        ("Wikimedia Commons", lambda: search_wikimedia_image(query, exclude_ids)),
        ("Pixabay", lambda: search_pixabay(query, pixabay_api_key, "image", exclude_ids)
         if pixabay_api_key else None),
        ("Unsplash", lambda: search_unsplash_image(query, unsplash_access_key, exclude_ids)),
        ("Pexels", lambda: search_pexels_image(query, pexels_api_key, exclude_ids)),
    ]
    errors = []
    for name, search in providers:
        try:
            asset = search()
            if asset:
                return asset
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    if errors:
        raise RuntimeError("All available stock image searches failed. " + " | ".join(errors))
    return None



def search_nasa_video(query, exclude_ids=None):
    """Search NASA's public API for downloadable video assets."""
    clean = _clean_query(query)
    try:
        response = requests.get(
            NASA_SEARCH_API,
            params={"q": clean, "media_type": "video", "page_size": 30},
            timeout=45,
        )
        response.raise_for_status()
        items = response.json().get("collection", {}).get("items", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"NASA video search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for item in items:
        data = (item.get("data") or [{}])[0]
        nasa_id = str(data.get("nasa_id", ""))
        if not nasa_id or nasa_id in excluded:
            continue
        try:
            assets = requests.get(
                f"https://images-api.nasa.gov/asset/{quote(nasa_id)}", timeout=30
            )
            assets.raise_for_status()
            links = assets.json()
        except (requests.RequestException, ValueError):
            continue
        urls = [u for u in links if isinstance(u, str)
                and u.lower().split("?")[0].endswith((".mp4", ".mov", ".m4v"))]
        if not urls:
            continue
        url = next((u for u in urls if "~orig" in u.lower()), urls[0])
        title = data.get("title", "NASA video")
        return {
            "url": url, "page_url": f"https://images.nasa.gov/details/{quote(nasa_id)}",
            "creator": data.get("photographer") or data.get("center") or "NASA",
            "id": nasa_id, "tags": title, "media_type": "video", "provider": "NASA",
            "attribution": f"Video: {title} — NASA ({data.get('center', 'NASA')})",
        }
    return None


def search_wikimedia_video(query, exclude_ids=None):
    """Search Commons for video files and retain each file's licence metadata."""
    clean = _clean_query(query)
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"filetype:video {clean}", "gsrnamespace": 6,
        "gsrlimit": 30, "prop": "imageinfo", "iiprop": "url|extmetadata",
    }
    headers = {"User-Agent": "NovaTrailVideoGenerator/1.0 (educational video app)"}
    try:
        response = requests.get(WIKIMEDIA_API, params=params, headers=headers, timeout=45)
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", {})
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Wikimedia video search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for page in pages.values():
        page_id = str(page.get("pageid", ""))
        if not page_id or page_id in excluded:
            continue
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("url")
        if not url or not url.lower().split("?")[0].endswith((".webm", ".ogv", ".ogg", ".mp4")):
            continue
        meta = info.get("extmetadata") or {}
        def meta_value(key, fallback=""):
            return (meta.get(key) or {}).get("value", fallback)
        artist = meta_value("Artist", "Wikimedia Commons contributor")
        licence = meta_value("LicenseShortName", "See file page")
        licence_url = meta_value("LicenseUrl", "")
        title = page.get("title", "Wikimedia Commons video")
        return {
            "url": url, "page_url": "https://commons.wikimedia.org/?curid=" + page_id,
            "creator": artist, "id": page_id, "tags": title,
            "media_type": "video", "provider": "Wikimedia Commons",
            "licence": licence, "licence_url": licence_url,
            "attribution": f"{title} — {artist}; licence: {licence}",
        }
    return None


def search_pexels_video(query, api_key, exclude_ids=None):
    """Search Pexels video clips; requires a Pexels API key."""
    if not api_key:
        return None
    try:
        response = requests.get(
            PEXELS_VIDEO_API,
            params={"query": _clean_query(query), "per_page": 30,
                    "orientation": "portrait"},
            headers={"Authorization": api_key.strip()},
            timeout=45,
        )
        response.raise_for_status()
        videos = response.json().get("videos", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Pexels video search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for video in videos:
        video_id = str(video.get("id", ""))
        if not video_id or video_id in excluded:
            continue
        files = [f for f in video.get("video_files", [])
                 if f.get("link") and f.get("file_type", "").startswith("video/")]
        if not files:
            continue
        # Prefer a moderate-resolution MP4 for predictable FFmpeg compatibility.
        mp4 = [f for f in files if f.get("file_type") == "video/mp4"]
        candidates = mp4 or files
        selected = min(
            candidates,
            key=lambda f: abs((f.get("width") or 1080) - 1080)
        )
        photographer = video.get("user", {}).get("name", "Pexels contributor")
        return {
            "url": selected["link"],
            "page_url": video.get("url", "https://www.pexels.com/videos/"),
            "creator": photographer, "id": video_id,
            "tags": video.get("url", "Pexels video"),
            "media_type": "video", "provider": "Pexels",
            "attribution": f"Video by {photographer} on Pexels",
        }
    return None


def search_all_stock_videos(query, pixabay_api_key=None, pexels_api_key=None,
                            exclude_ids=None):
    """Try configured stock-video providers and return the first unused clip."""
    providers = [
        ("Pixabay", lambda: search_pixabay(query, pixabay_api_key, "video", exclude_ids)
         if pixabay_api_key else None),
        ("Pexels", lambda: search_pexels_video(query, pexels_api_key, exclude_ids)),
        ("NASA", lambda: search_nasa_video(query, exclude_ids)),
        ("Wikimedia Commons", lambda: search_wikimedia_video(query, exclude_ids)),
    ]
    errors = []
    for name, search in providers:
        try:
            asset = search()
            if asset:
                return asset
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    if errors:
        raise RuntimeError("Stock video search failed. " + " | ".join(errors))
    return None


def download_stock_media(asset, output_path):
    if not asset or not asset.get("url"):
        raise ValueError("No stock media asset was selected.")
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    try:
        response = requests.get(asset["url"], stream=True, timeout=180,
                                headers={"User-Agent": "NovaTrailVideoGenerator/1.0"})
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").lower()
        if "text/html" in content_type:
            raise RuntimeError("The provider returned a web page instead of an image/video file.")
        with open(output_path, "wb") as target:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    target.write(chunk)
    except requests.RequestException as exc:
        raise RuntimeError(f"Could not download {asset.get('provider', 'stock')} media: {exc}") from exc
    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Downloaded stock media file is empty.")
    return output_path
