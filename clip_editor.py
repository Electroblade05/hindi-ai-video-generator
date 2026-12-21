"""User-directed clip trimming and assembly for NovaTrail.

Only process media the user owns or is licensed to edit. This module does not
attempt to bypass DRM, login walls, private links, or access controls.
"""
import ipaddress
import os
import re
import socket
import subprocess
import tempfile
from urllib.parse import urlparse

import streamlit as st


ALLOWED_HOSTS = (
    "youtube.com", "youtu.be", "youtube-nocookie.com",
    "vimeo.com", "twitch.tv", "archive.org",
)
MAX_SOURCE_BYTES = 500 * 1024 * 1024
MAX_OUTPUT_SECONDS = 180


def _validate_source_url(url):
    parsed = urlparse((url or "").strip())
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Use a public HTTPS video URL.")
    host = parsed.hostname.lower().rstrip(".")
    if not any(host == domain or host.endswith("." + domain) for domain in ALLOWED_HOSTS):
        raise ValueError(
            "URL importing currently supports public YouTube, Vimeo, Twitch and Internet Archive links. "
            "For other sources, upload the video file instead."
        )
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        for item in addresses:
            ip = ipaddress.ip_address(item[4][0])
            if not ip.is_global:
                raise ValueError("The URL resolves to a non-public network address and cannot be imported.")
    except socket.gaierror as error:
        raise ValueError("The video host could not be reached.") from error


def _run(command):
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or "Media processing failed.")[-1800:])


def _probe_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError("Could not read the video's duration. Check that it is a valid video.")
    try:
        return float(result.stdout.strip())
    except (TypeError, ValueError) as error:
        raise RuntimeError("The source video has no readable duration.") from error


def _download_source(url, destination):
    _validate_source_url(url)
    try:
        import yt_dlp
    except ImportError as error:
        raise RuntimeError("URL importing is unavailable because yt-dlp is not installed.") from error

    options = {
        "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": destination,
        "noplaylist": True,
        "max_filesize": MAX_SOURCE_BYTES,
        "socket_timeout": 25,
        "retries": 2,
        "quiet": True,
        "no_warnings": True,
        "overwrites": True,
    }
    with yt_dlp.YoutubeDL(options) as downloader:
        info = downloader.extract_info(url, download=True)
        if info.get("is_live"):
            raise RuntimeError("Live streams cannot be imported. Use a completed video or upload a recording.")
        if info.get("duration") and info["duration"] > 7200:
            raise RuntimeError("For hosted processing, source videos are limited to 2 hours.")
    candidates = [destination, destination + ".mp4"]
    actual = next((path for path in candidates if os.path.isfile(path)), None)
    if not actual:
        root, _ = os.path.splitext(destination)
        actual = next((root + ext for ext in (".mp4", ".mkv", ".webm", ".mov") if os.path.isfile(root + ext)), None)
    if not actual:
        raise RuntimeError("The source download did not produce a readable video file.")
    return actual


def _parse_ranges(raw, duration):
    ranges = []
    for line_number, line in enumerate((raw or "").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\s*(?:-|–|,)\s*", line, maxsplit=1)
        if len(parts) != 2:
            raise ValueError(f"Line {line_number}: use START - END, for example 00:00:12 - 00:00:24.")
        def seconds(value):
            fields = value.strip().split(":")
            if not 1 <= len(fields) <= 3:
                raise ValueError("Use seconds, MM:SS, or HH:MM:SS timestamps.")
            try:
                numbers = [float(field) for field in fields]
            except ValueError as error:
                raise ValueError(f"Invalid timestamp: {value}") from error
            if any(number < 0 for number in numbers):
                raise ValueError("Timestamps cannot be negative.")
            total = 0.0
            for number in numbers:
                total = total * 60 + number
            return total
        start, end = map(seconds, parts)
        if end <= start:
            raise ValueError(f"Line {line_number}: end time must be after start time.")
        if end > duration + 0.25:
            raise ValueError(f"Line {line_number}: end time exceeds the source duration ({duration:.1f}s).")
        if end - start > 180:
            raise ValueError(f"Line {line_number}: each selected clip must be 3 minutes or shorter.")
        ranges.append((start, end))
    if not ranges:
        raise ValueError("Add at least one timestamp range.")
    if len(ranges) > 20:
        raise ValueError("Select up to 20 ranges at a time.")
    if sum(end - start for start, end in ranges) > MAX_OUTPUT_SECONDS:
        raise ValueError("Combined output is limited to 180 seconds. Shorten or remove some ranges.")
    return ranges


def _render_clips(source, ranges, output_path, aspect):
    with tempfile.TemporaryDirectory(prefix="novatrail_clips_") as work:
        parts = []
        width, height = (1080, 1920) if aspect == "9:16 Shorts" else (1920, 1080)
        for index, (start, end) in enumerate(ranges, start=1):
            part = os.path.join(work, f"clip_{index:02d}.mp4")
            video_filter = (
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1,fps=30,format=yuv420p"
            )
            _run([
                "ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", source,
                "-t", f"{end - start:.3f}", "-map", "0:v:0", "-map", "0:a?",
                "-vf", video_filter, "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "22", "-c:a", "aac", "-b:a", "160k",
                "-ar", "48000", "-movflags", "+faststart", part,
            ])
            parts.append(part)
        concat_file = os.path.join(work, "concat.txt")
        with open(concat_file, "w", encoding="utf-8") as handle:
            for part in parts:
                handle.write("file '" + part.replace("'", "'\\''") + "'\n")
        _run([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_file,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", output_path,
        ])


def render_clip_editor():
    st.title("✂️ NovaTrail Clip Editor")
    st.write("Import a video you own or have permission to edit, select the moments you want, and export a vertical Short or widescreen video.")
    st.warning(
        "Use only footage you own or are licensed to edit. URL import does not bypass private links, DRM, "
        "login requirements or platform restrictions. Some URLs may be unavailable to hosted servers."
    )
    source_mode = st.radio("Video source", ["Upload a video", "Import from supported URL"], horizontal=True)
    uploaded = None
    source_url = ""
    if source_mode == "Upload a video":
        uploaded = st.file_uploader(
            "Choose a video file",
            type=["mp4", "mov", "m4v", "webm", "mkv"],
            help="Maximum upload size is controlled by the Streamlit deployment.",
            key="clip_editor_upload",
        )
    else:
        source_url = st.text_input(
            "Public video URL",
            placeholder="https://www.youtube.com/watch?v=...",
            key="clip_editor_url",
        )
    aspect = st.selectbox("Output format", ["9:16 Shorts", "16:9 YouTube"], key="clip_editor_aspect")
    st.markdown("**Choose the moments to keep**")
    st.caption("Enter one range per line. Examples: 00:00:12 - 00:00:24 or 01:12 - 01:35. Selected clips are joined in the order listed.")
    ranges_text = st.text_area(
        "Clip ranges",
        value="00:00:05 - 00:00:18\n00:00:42 - 00:00:58",
        height=110,
        key="clip_editor_ranges",
    )
    st.caption("This first version uses your timestamps; automatic AI highlight detection and word-level captions are not included yet.")
    make_clips = st.button("✂️ Cut and export video", type="primary", use_container_width=True)
    if make_clips:
        if uploaded is None and not source_url.strip():
            st.error("Upload a video or enter a supported public URL.")
            return
        with tempfile.TemporaryDirectory(prefix="novatrail_source_") as work:
            try:
                progress = st.progress(0.05)
                if uploaded is not None:
                    if uploaded.size > MAX_SOURCE_BYTES:
                        raise ValueError("The uploaded video exceeds the 500 MB processing limit.")
                    source_path = os.path.join(work, "source_" + os.path.basename(uploaded.name))
                    with open(source_path, "wb") as handle:
                        handle.write(uploaded.getbuffer())
                else:
                    st.info("Importing the public video URL...")
                    source_path = _download_source(source_url.strip(), os.path.join(work, "source.%(ext)s"))
                progress.progress(0.35)
                duration = _probe_duration(source_path)
                if duration <= 0 or duration > 7200:
                    raise ValueError("Source duration must be between 1 second and 2 hours.")
                ranges = _parse_ranges(ranges_text, duration)
                output_path = os.path.join(work, "novatrail_edited.mp4")
                st.info(f"Processing {len(ranges)} selected clip(s) from a {duration / 60:.1f}-minute source...")
                _render_clips(source_path, ranges, output_path, aspect)
                progress.progress(1.0)
                with open(output_path, "rb") as handle:
                    video_bytes = handle.read()
                st.success("Clip edit exported successfully.")
                st.video(video_bytes)
                st.download_button(
                    "⬇️ Download edited MP4",
                    data=video_bytes,
                    file_name="novatrail_short.mp4" if aspect == "9:16 Shorts" else "novatrail_video.mp4",
                    mime="video/mp4",
                    use_container_width=True,
                )
            except Exception as error:
                st.error(f"Clip editing failed: {error}")
