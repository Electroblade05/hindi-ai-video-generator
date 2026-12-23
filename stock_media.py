import os
import requests
import time
import re
from urllib.parse import quote

IMAGE_API = "https://pixabay.com/api/"
VIDEO_API = "https://pixabay.com/api/videos/"
NASA_SEARCH_API = "https://images-api.nasa.gov/search"
WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
UNSPLASH_API = "https://api.unsplash.com/search/photos"
PEXELS_API = "https://api.pexels.com/v1/search"
PEXELS_VIDEO_API = "https://api.pexels.com/v1/videos/search"
OPENVERSE_IMAGE_API = "https://api.openverse.org/v1/images/"
INTERNET_ARCHIVE_SEARCH_API = "https://archive.org/advancedsearch.php"
INTERNET_ARCHIVE_METADATA_API = "https://archive.org/metadata/"
SMITHSONIAN_SEARCH_API = "https://api.si.edu/openaccess/api/v1.0/search"
EUROPEANA_SEARCH_API = "https://api.europeana.eu/record/v2/search.json"
FLICKR_REST_API = "https://api.flickr.com/services/rest/"
COVERR_VIDEOS_API = "https://api.coverr.co/videos"


def _clean_query(query):
    clean = " ".join((query or "").split())[:180]
    if not clean:
        raise ValueError("Stock image search query is empty.")
    return clean


# Remove camera/style language before querying catalogues. Scene prompts often begin
# with production instructions, which otherwise push the actual subject out of NASA's
# 180-character search window.
_TOPIC_QUERY_STOPWORDS = _STOCK_QUERY_STOPWORDS if "_STOCK_QUERY_STOPWORDS" in globals() else {
    "vertical", "cinematic", "realistic", "photorealistic", "documentary",
    "animation", "animated", "visualisation", "visualization", "visual",
    "shot", "scene", "camera", "movement", "moving", "slowly", "smooth",
    "dramatic", "lighting", "background", "quality", "resolution", "watermark",
    "show", "shows", "revealing", "reveal", "transition", "portrait", "wide",
    "close", "up", "down", "push", "zoom", "pan", "style", "inspired",
    "scientific", "scientifically", "accurate", "detailed", "render", "rendered",
    "image", "video", "footage", "stock", "frame", "frames", "high", "definition",
    "text", "labels", "label", "logo", "logos", "composition", "texture", "textures",
    "color", "colour", "colours", "colors", "environment", "atmosphere",
    "subject", "object", "objects", "view", "viewpoint", "angle", "establishing",
    "closeup", "detail", "visuals", "showing", "3d", "4k", "8k", "1080p",
    "cutaway", "photography", "thick", "rich", "slow", "fast", "gently", "subtle",
    "subtly", "same", "consistent", "alternate", "beat", "professional",
    "planet", "planets", "space", "universe", "galaxy", "galaxies", "solar",
    "system", "science", "scientist", "scientists", "technology", "tech",
    "digital", "future", "computer", "computers", "robot", "robots",
    "machine", "machines", "star", "stars", "moons",
}
_SPECIFIC_CELESTIAL_TERMS = {
    "earth", "moon", "mars", "jupiter", "saturn", "venus", "mercury",
    "neptune", "uranus", "pluto", "sun", "voyager", "hubble", "webb",
    "jwst", "iss", "haumea", "ceres", "eris", "titan", "europa",
}


def _topic_search_query(query, max_terms=8):
    """Extract subject-first search terms from a long visual-production prompt."""
    words = re.findall(r"[a-z0-9]+", str(query or "").lower())
    selected = []
    for word in words:
        if word.isdigit() or len(word) < 3:
            continue
        if word in _TOPIC_QUERY_STOPWORDS and word not in _SPECIFIC_CELESTIAL_TERMS:
            continue
        if word not in selected:
            selected.append(word)
        if len(selected) >= max_terms:
            break
    return " ".join(selected) or _clean_query(query)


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
    """Search NASA's public Images API and choose the most relevant usable image."""
    clean = _clean_query(_topic_search_query(query))
    try:
        response = requests.get(
            NASA_SEARCH_API,
            params={"q": clean, "media_type": "image", "page_size": 50},
            timeout=45,
        )
        response.raise_for_status()
        items = response.json().get("collection", {}).get("items", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"NASA image search failed: {exc}") from exc

    excluded = {str(x) for x in (exclude_ids or [])}
    ranked = []
    for item in items:
        data = (item.get("data") or [{}])[0]
        nasa_id = str(data.get("nasa_id", ""))
        if not nasa_id or nasa_id in excluded:
            continue
        metadata = {
            "title": data.get("title", ""),
            "description": data.get("description", ""),
            "tags": " ".join(str(k) for k in (data.get("keywords") or [])),
        }
        score = stock_asset_relevance(clean, metadata)
        if score > 0:
            ranked.append((score, data, nasa_id))

    # Test the strongest metadata matches first; don't let an unrelated first
    # search result hide a relevant NASA asset further down the result page.
    ranked.sort(key=lambda candidate: candidate[0], reverse=True)
    for score, data, nasa_id in ranked:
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
        url = next((u for u in image_urls if "~orig" in u.lower()), image_urls[0])
        title = data.get("title", "NASA image")
        center = data.get("center", "NASA")
        keywords = data.get("keywords") or []
        searchable_metadata = " ".join(
            [str(title), str(data.get("description", ""))]
            + [str(keyword) for keyword in keywords]
        )
        return {
            "url": url,
            "page_url": f"https://images.nasa.gov/details/{quote(nasa_id)}",
            "creator": data.get("photographer") or center,
            "id": nasa_id,
            "tags": searchable_metadata,
            "description": data.get("description", ""),
            "media_type": "image",
            "provider": "NASA",
            "relevance_score": score,
            "attribution": f"Image: {title} — NASA ({center})",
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



def _rights_are_commercially_usable(rights):
    """Conservative allow-list for assets intended for monetized video editing."""
    value = (rights or "").lower()
    if not value:
        return False
    blocked = ("by-nc", "noncommercial", "non-commercial", "all rights reserved",
               "copyright", "unknown", "no known")
    if any(term in value for term in blocked):
        return False
    allowed = ("creativecommons.org/publicdomain/zero", "creativecommons.org/publicdomain/mark",
               "creativecommons.org/licenses/by/", "creativecommons.org/licenses/by-sa/",
               "creativecommons.org/licenses/by/4", "creativecommons.org/licenses/by-sa/4",
               "public domain", "cc0", "cc by", "cc by-sa")
    return any(term in value for term in allowed)


_OPENVERSE_COOLDOWN_UNTIL = 0.0


def search_openverse_image(query, exclude_ids=None):
    """Search openly licensed images; temporarily skip the provider after rate limiting."""
    global _OPENVERSE_COOLDOWN_UNTIL
    if time.monotonic() < _OPENVERSE_COOLDOWN_UNTIL:
        return None
    try:
        response = requests.get(
            OPENVERSE_IMAGE_API,
            params={"q": _clean_query(query), "page_size": 15,
                    "license": "cc0,by,by-sa", "mature": "false"},
            timeout=30,
            headers={"User-Agent": "NovaTrailVideoGenerator/1.0 (educational video app)"},
        )
        if response.status_code == 429:
            # Respect Retry-After when supplied; otherwise pause this provider for 15 minutes.
            retry_after = response.headers.get("Retry-After", "")
            try:
                cooldown = max(60, min(int(retry_after), 3600))
            except (TypeError, ValueError):
                cooldown = 900
            _OPENVERSE_COOLDOWN_UNTIL = time.monotonic() + cooldown
            return None
        response.raise_for_status()
        results = response.json().get("results", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Openverse image search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for item in results:
        item_id = str(item.get("id", ""))
        url = item.get("url")
        license_code = (item.get("license") or "").lower()
        if not item_id or item_id in excluded or not url:
            continue
        if license_code not in ("cc0", "by", "by-sa"):
            continue
        return {
            "url": url, "page_url": item.get("foreign_landing_url") or item.get("detail_url") or "https://openverse.org/",
            "creator": item.get("creator") or "Openverse contributor",
            "id": "openverse:" + item_id, "tags": item.get("title") or "Openverse image",
            "media_type": "image", "provider": "Openverse",
            "licence": (license_code.upper() + " " + str(item.get("license_version") or "")).strip(),
            "licence_url": item.get("license_url", ""),
            "attribution": item.get("attribution") or f"{item.get('title', 'Image')} by {item.get('creator', 'unknown creator')} ({license_code})",
        }
    return None


def search_internet_archive(query, media_type="video", exclude_ids=None):
    """Search Internet Archive and download only files with an explicit reusable licence."""
    clean = _clean_query(query)
    mediatype = "movies" if media_type == "video" else "image"
    params = {
        "q": f"({clean}) AND mediatype:{mediatype}",
        "fl[]": ["identifier", "title", "creator", "licenseurl", "description"],
        "rows": 30, "output": "json",
    }
    try:
        response = requests.get(INTERNET_ARCHIVE_SEARCH_API, params=params, timeout=45)
        response.raise_for_status()
        docs = response.json().get("response", {}).get("docs", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Internet Archive {media_type} search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    extensions = (".mp4", ".m4v", ".mov", ".webm", ".ogv", ".avi") if media_type == "video" else (".jpg", ".jpeg", ".png", ".webp")
    for doc in docs:
        identifier = str(doc.get("identifier", ""))
        rights = doc.get("licenseurl", "")
        if not identifier or identifier in excluded or not _rights_are_commercially_usable(rights):
            continue
        try:
            meta_response = requests.get(INTERNET_ARCHIVE_METADATA_API + quote(identifier), timeout=35)
            meta_response.raise_for_status()
            files = meta_response.json().get("files", [])
        except (requests.RequestException, ValueError):
            continue
        candidates = [
            f for f in files
            if str(f.get("name", "")).lower().endswith(extensions)
            and not f.get("private") and not f.get("source") == "metadata"
        ]
        if not candidates:
            continue
        # Prefer MP4 for videos and larger image originals, while avoiding thumbnails.
        if media_type == "video":
            candidates.sort(key=lambda f: (not f["name"].lower().endswith(".mp4"), -int(f.get("size") or 0)))
        else:
            candidates.sort(key=lambda f: -int(f.get("size") or 0))
        filename = candidates[0]["name"]
        title = doc.get("title") or identifier
        creator = doc.get("creator") or "Internet Archive contributor"
        return {
            "url": f"https://archive.org/download/{quote(identifier)}/{quote(filename)}",
            "page_url": f"https://archive.org/details/{quote(identifier)}",
            "creator": creator, "id": identifier, "tags": title,
            "media_type": media_type, "provider": "Internet Archive",
            "licence": rights, "licence_url": rights,
            "attribution": f"{title} — {creator}; rights: {rights}",
        }
    return None



def search_google_licensed_image(query, api_key, search_engine_id, exclude_ids=None):
    """Search Google Programmable Search image results filtered to commercial-friendly licences.

    Google only supplies candidate image URLs and source pages. The source page's
    actual licence must still be checked before publishing; a search filter is
    not a legal guarantee.
    """
    if not api_key or not search_engine_id:
        return None
    try:
        response = requests.get(
            "https://www.googleapis.com/customsearch/v1",
            params={
                "key": api_key.strip(),
                "cx": search_engine_id.strip(),
                "q": _clean_query(query),
                "searchType": "image",
                "safe": "active",
                "num": 10,
                "imgSize": "large",
                # Exclude non-commercial and no-derivatives licences.
                "rights": "cc_publicdomain,cc_attribute,cc_sharealike",
            },
            timeout=35,
        )
        response.raise_for_status()
        items = response.json().get("items", [])
    except (requests.RequestException, ValueError) as exc:
        # Missing/invalid Google credentials should not break other providers.
        raise RuntimeError(f"Google Images search failed: {exc}") from exc

    excluded = {str(x) for x in (exclude_ids or [])}
    for item in items:
        image_url = item.get("link")
        source_url = (item.get("image") or {}).get("contextLink")
        if not image_url or not source_url or image_url in excluded:
            continue
        title = item.get("title") or "Google Images result"
        return {
            "url": image_url,
            "page_url": source_url,
            "creator": item.get("displayLink") or "Original publisher",
            "id": "google:" + image_url,
            "tags": title,
            "media_type": "image",
            "provider": "Google Images (licence-filtered discovery)",
            "licence": "Google usage-rights filter: public domain / attribution / share-alike; verify source",
            "licence_url": source_url,
            "attribution": f"{title} — source: {item.get('displayLink', source_url)}; verify original licence and attribution",
        }

def search_smithsonian_image(query, api_key, exclude_ids=None):
    """Search Smithsonian Open Access; only accept media explicitly marked CC0."""
    if not api_key:
        return None
    try:
        response = requests.get(
            SMITHSONIAN_SEARCH_API,
            params={"q": _clean_query(query), "api_key": api_key.strip(),
                    "rows": 30, "start": 0, "online_media_type": "Images"},
            timeout=45,
        )
        response.raise_for_status()
        rows = response.json().get("response", {}).get("rows", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Smithsonian search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for row in rows:
        content = row.get("content") or {}
        identifier = str(content.get("descriptiveNonRepeating", {}).get("record_ID", ""))
        media = content.get("online_media", {}).get("media", [])
        if not identifier or identifier in excluded:
            continue
        for item in media:
            if not item.get("content"):
                continue
            usage = item.get("usage") or {}
            rights = " ".join(str(usage.get(k, "")) for k in ("access", "usage", "creditLine"))
            if "cc0" not in rights.lower() and "public domain" not in rights.lower():
                continue
            return {
                "url": item["content"],
                "page_url": content.get("descriptiveNonRepeating", {}).get("record_link") or "https://www.si.edu/openaccess/",
                "creator": item.get("idsId") or "Smithsonian Institution",
                "id": identifier, "tags": content.get("freetext", {}).get("title", [{}])[0].get("content", "Smithsonian object"),
                "media_type": "image", "provider": "Smithsonian Open Access",
                "licence": "CC0 / Public Domain", "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "attribution": f"Smithsonian Open Access — {identifier} (CC0/Public Domain)",
            }
    return None


def search_europeana_image(query, api_key, exclude_ids=None):
    """Search Europeana and accept only records with commercial-friendly rights statements."""
    if not api_key:
        return None
    try:
        response = requests.get(
            EUROPEANA_SEARCH_API,
            params={"wskey": api_key.strip(), "query": _clean_query(query),
                    "media": "true", "thumbnail": "true", "rows": 30,
                    "qf": 'RIGHTS:"http://creativecommons.org/publicdomain/zero/1.0/" OR RIGHTS:"http://creativecommons.org/licenses/by/4.0/" OR RIGHTS:"http://creativecommons.org/licenses/by-sa/4.0/" OR RIGHTS:"http://creativecommons.org/publicdomain/mark/1.0/"'},
            timeout=45,
        )
        response.raise_for_status()
        items = response.json().get("items", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Europeana search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for item in items:
        identifier = str(item.get("id", ""))
        rights = item.get("rights", [""])[0] if item.get("rights") else ""
        previews = item.get("edmPreview") or []
        image_url = (item.get("edmIsShownBy") or [None])[0] or (previews[0] if previews else None)
        if not identifier or identifier in excluded or not image_url or not _rights_are_commercially_usable(rights):
            continue
        title = (item.get("title") or ["Europeana item"])[0]
        creator = (item.get("dcCreator") or ["Europeana contributor"])[0]
        return {
            "url": image_url, "page_url": "https://www.europeana.eu/item" + identifier,
            "creator": creator, "id": identifier, "tags": title,
            "media_type": "image", "provider": "Europeana",
            "licence": rights, "licence_url": rights,
            "attribution": f"{title} — {creator}; rights: {rights}",
        }
    return None


def search_flickr_image(query, api_key, exclude_ids=None):
    """Search Flickr photos. Enable only after explicit permission for commercial API use."""
    if not api_key:
        return None
    try:
        response = requests.get(
            FLICKR_REST_API,
            params={"method": "flickr.photos.search", "api_key": api_key.strip(),
                    "text": _clean_query(query), "format": "json", "nojsoncallback": 1,
                    "per_page": 30, "media": "photos", "content_type": 1,
                    "license": "4,5,9,10",
                    "extras": "url_o,url_l,license,owner_name"},
            timeout=45,
        )
        response.raise_for_status()
        photos = response.json().get("photos", {}).get("photo", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Flickr search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for photo in photos:
        photo_id = str(photo.get("id", ""))
        url = photo.get("url_o") or photo.get("url_l")
        if not photo_id or photo_id in excluded or not url:
            continue
        licence_names = {"4": "CC BY 2.0", "5": "CC BY-SA 2.0", "9": "CC0", "10": "Public Domain Mark"}
        licence = licence_names.get(str(photo.get("license")), "See Flickr licence")
        owner = photo.get("ownername", "Flickr contributor")
        return {
            "url": url, "page_url": f"https://www.flickr.com/photos/{photo.get('owner', '')}/{photo_id}",
            "creator": owner, "id": "flickr:" + photo_id, "tags": photo.get("title", "Flickr photo"),
            "media_type": "image", "provider": "Flickr",
            "licence": licence, "licence_url": "https://www.flickr.com/creativecommons/",
            "attribution": f"{photo.get('title', 'Photo')} by {owner} on Flickr ({licence})",
        }
    return None


def search_coverr_video(query, api_key, exclude_ids=None):
    """Search Coverr's official stock video API; API key required."""
    if not api_key:
        return None
    try:
        response = requests.get(
            COVERR_VIDEOS_API,
            params={"query": _clean_query(query), "page": 0, "page_size": 30,
                    "filter": "is_premium:false", "urls": "true"},
            headers={"x-api-key": api_key.strip()},
            timeout=45,
        )
        response.raise_for_status()
        hits = response.json().get("hits", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Coverr video search failed: {exc}") from exc
    excluded = {str(x) for x in (exclude_ids or [])}
    for item in hits:
        item_id = str(item.get("id", ""))
        urls = item.get("urls") or {}
        url = urls.get("mp4_download") or urls.get("mp4")
        if not item_id or item_id in excluded or not url:
            continue
        return {
            "url": url, "page_url": f"https://coverr.co/videos/{item_id}",
            "creator": "Coverr", "id": "coverr:" + item_id,
            "tags": item.get("title") or item.get("description") or "Coverr video",
            "media_type": "video", "provider": "Coverr",
            "licence": "Coverr licence (verify current terms)",
            "licence_url": "https://coverr.co/license",
            "attribution": f"{item.get('title', 'Stock video')} — Coverr",
        }
    return None



# Terms that describe visual style or generic footage, not the actual subject.
_STOCK_QUERY_STOPWORDS = {
    "vertical", "cinematic", "realistic", "photorealistic", "documentary",
    "animation", "animated", "visualisation", "visualization", "visual",
    "shot", "scene", "camera", "movement", "moving", "slowly", "smooth",
    "dramatic", "lighting", "background", "quality", "resolution", "watermark",
    "show", "shows", "revealing", "reveal", "transition", "portrait", "wide",
    "close", "up", "down", "push", "zoom", "pan", "style", "inspired",
    "scientific", "accurate", "detailed", "render", "rendered", "image",
    "video", "footage", "stock", "frame", "frames", "shot", "camera",
    "beautiful", "professional", "high", "definition", "4k", "8k", "1080p",
    "text", "labels", "label", "logo", "logos", "watermark", "composition",
    "lighting", "texture", "textures", "color", "colour", "colours", "colors",
    "environment", "environmental", "atmosphere", "dramatic", "smoothly",
    "slow", "fast", "gently", "subtle", "subtly", "same", "consistent",
    "subject", "object", "objects", "view", "viewpoint", "angle", "angle",
    "establishing", "wide", "closeup", "close-up", "detail", "detailed",
    "visuals", "visualize", "visualise", "showing", "shows", "reveals",
    # Broad category words are not enough to prove that a clip depicts the
    # requested subject (e.g. a random planet is not automatically Haumea).
    "planet", "planets", "space", "universe", "earth", "moon", "moons",
    "star", "stars", "galaxy", "galaxies", "solar", "system", "science",
    "scientist", "scientists", "technology", "tech", "digital", "future",
    "computer", "computers", "robot", "robots", "machine", "machines",
}

def stock_asset_relevance(query, asset):
    """Return a conservative subject-match score; zero means reject the result."""
    focused_query = _topic_search_query(query, max_terms=10)
    query_words = {
        word for word in re.findall(r"[a-z0-9]+", focused_query.lower())
        if len(word) >= 4 and (
            word not in _STOCK_QUERY_STOPWORDS or word in _SPECIFIC_CELESTIAL_TERMS
        ) and not word.isdigit()
    }
    metadata = " ".join(str(asset.get(key, "")) for key in ("tags", "title", "description")).lower()
    asset_words = set(re.findall(r"[a-z0-9]+", metadata))
    if not query_words or not asset_words:
        return 0
    matched = query_words & asset_words
    if len(matched) >= 2:
        return len(matched) * 2
    only_match = next(iter(matched), "")
    return 1 if len(only_match) >= 6 or only_match in _SPECIFIC_CELESTIAL_TERMS else 0


def search_all_stock_images(query, pixabay_api_key=None, unsplash_access_key=None,
                            pexels_api_key=None, openverse_enabled=True,
                            smithsonian_api_key=None, europeana_api_key=None,
                            flickr_api_key=None, flickr_commercial_approved=False,
                            google_api_key=None, google_search_engine_id=None,
                            exclude_ids=None):
    """Try every configured image provider in order; return the first unused match."""
    # Search with the subject-first phrase, not the full camera/style prompt.
    focused_query = _topic_search_query(query)
    providers = [
        ("NASA", lambda: search_nasa_image(focused_query, exclude_ids)),
        ("Wikimedia Commons", lambda: search_wikimedia_image(focused_query, exclude_ids)),
        ("Openverse", lambda: search_openverse_image(focused_query, exclude_ids) if openverse_enabled else None),
        ("Internet Archive", lambda: search_internet_archive(focused_query, "image", exclude_ids)),
        ("Smithsonian Open Access", lambda: search_smithsonian_image(focused_query, smithsonian_api_key, exclude_ids)),
        ("Europeana", lambda: search_europeana_image(focused_query, europeana_api_key, exclude_ids)),
        ("Flickr", lambda: search_flickr_image(focused_query, flickr_api_key, exclude_ids)
         if flickr_commercial_approved else None),
        ("Pixabay", lambda: search_pixabay(focused_query, pixabay_api_key, "image", exclude_ids)
         if pixabay_api_key else None),
        ("Unsplash", lambda: search_unsplash_image(focused_query, unsplash_access_key, exclude_ids)),
        ("Pexels", lambda: search_pexels_image(focused_query, pexels_api_key, exclude_ids)),
        ("Google Images", lambda: search_google_licensed_image(
            focused_query, google_api_key, google_search_engine_id, exclude_ids
        )),
    ]
    errors = []
    for name, search in providers:
        try:
            asset = search()
            if asset:
                relevance = stock_asset_relevance(focused_query, asset)
                if relevance > 0:
                    asset["relevance_score"] = relevance
                    return asset
                # Do not accept visually unrelated results just because a provider
                # returned something. Continue through the remaining providers.
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    if errors:
        raise RuntimeError("All available stock image searches failed. " + " | ".join(errors))
    return None



def search_nasa_video(query, exclude_ids=None):
    """Search NASA's public API and choose the most relevant usable video."""
    clean = _clean_query(_topic_search_query(query))
    try:
        response = requests.get(
            NASA_SEARCH_API,
            params={"q": clean, "media_type": "video", "page_size": 50},
            timeout=45,
        )
        response.raise_for_status()
        items = response.json().get("collection", {}).get("items", [])
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"NASA video search failed: {exc}") from exc

    excluded = {str(x) for x in (exclude_ids or [])}
    ranked = []
    for item in items:
        data = (item.get("data") or [{}])[0]
        nasa_id = str(data.get("nasa_id", ""))
        if not nasa_id or nasa_id in excluded:
            continue
        metadata = {
            "title": data.get("title", ""),
            "description": data.get("description", ""),
            "tags": " ".join(str(k) for k in (data.get("keywords") or [])),
        }
        score = stock_asset_relevance(clean, metadata)
        if score > 0:
            ranked.append((score, data, nasa_id))

    ranked.sort(key=lambda candidate: candidate[0], reverse=True)
    for score, data, nasa_id in ranked:
        try:
            asset_response = requests.get(
                f"https://images-api.nasa.gov/asset/{quote(nasa_id)}", timeout=35
            )
            asset_response.raise_for_status()
            manifest = asset_response.json()
        except (requests.RequestException, ValueError):
            continue

        entries = manifest.get("collection", {}).get("items", []) if isinstance(manifest, dict) else []
        urls = [
            entry.get("href") for entry in entries
            if isinstance(entry, dict) and isinstance(entry.get("href"), str)
        ]
        if isinstance(manifest, list):
            urls.extend(value for value in manifest if isinstance(value, str))
        elif isinstance(manifest, dict):
            urls.extend(value for value in manifest.get("items", []) if isinstance(value, str))

        video_urls = [
            url for url in urls
            if url.lower().split("?")[0].endswith((".mp4", ".mov", ".m4v", ".webm"))
        ]
        if not video_urls:
            continue

        url = next((u for u in video_urls if u.lower().split("?")[0].endswith(".mp4")), video_urls[0])
        title = data.get("title", "NASA video")
        center = data.get("center", "NASA")
        keywords = data.get("keywords") or []
        searchable_metadata = " ".join(
            [str(title), str(data.get("description", ""))]
            + [str(keyword) for keyword in keywords]
        )
        return {
            "url": url,
            "page_url": f"https://images.nasa.gov/details/{quote(nasa_id)}",
            "creator": data.get("photographer") or center,
            "id": nasa_id,
            "tags": searchable_metadata,
            "description": data.get("description", ""),
            "media_type": "video",
            "provider": "NASA",
            "relevance_score": score,
            "attribution": f"Video: {title} — NASA ({center})",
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
                            coverr_api_key=None, exclude_ids=None):
    """Try configured stock-video providers and return the first unused clip."""
    # Prefer primary-source NASA footage before commercial stock libraries.
    focused_query = _topic_search_query(query)
    providers = [
        ("NASA", lambda: search_nasa_video(focused_query, exclude_ids)),
        ("Wikimedia Commons", lambda: search_wikimedia_video(focused_query, exclude_ids)),
        ("Pixabay", lambda: search_pixabay(focused_query, pixabay_api_key, "video", exclude_ids)
         if pixabay_api_key else None),
        ("Pexels", lambda: search_pexels_video(focused_query, pexels_api_key, exclude_ids)),
        ("Coverr", lambda: search_coverr_video(focused_query, coverr_api_key, exclude_ids)),
        ("Internet Archive", lambda: search_internet_archive(focused_query, "video", exclude_ids)),
    ]
    errors = []
    for name, search in providers:
        try:
            asset = search()
            if asset:
                relevance = stock_asset_relevance(focused_query, asset)
                if relevance > 0:
                    asset["relevance_score"] = relevance
                    return asset
                # Do not accept visually unrelated results just because a provider
                # returned something. Continue through the remaining providers.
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
