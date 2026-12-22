
import os
import re
import subprocess

from config import FONT_DIR

FFMPEG = "ffmpeg"


def run_ffmpeg(command):
    """Execute FFmpeg and report useful errors."""
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "FFmpeg is not installed or not available in PATH."
        ) from exc

    if result.returncode != 0:
        raise RuntimeError(
            "FFmpeg error:\n" + result.stderr[-6000:]
        )

    return result


def prepare_output(output_path):
    if not output_path:
        raise ValueError("Output path is required.")

    os.makedirs(
        os.path.dirname(os.path.abspath(output_path)),
        exist_ok=True
    )


def validate_files(paths, description):
    if not paths:
        raise ValueError(
            f"No {description} files provided."
        )

    valid = [
        os.fspath(path)
        for path in paths
        if path and os.path.isfile(path)
    ]

    if not valid:
        raise FileNotFoundError(
            f"No valid {description} files found."
        )

    return valid


def create_concat_list(paths, output_path, name):
    directory = os.path.dirname(
        os.path.abspath(output_path)
    )

    list_path = os.path.join(
        directory,
        f"{name}_concat_list.txt"
    )

    with open(
        list_path, "w", encoding="utf-8"
    ) as file:

        for path in paths:
            path = os.path.abspath(path).replace("\\", "/")
            path = path.replace("'", "'\\''")
            file.write(f"file '{path}'\n")

    return list_path


def concatenate_videos(
    video_paths=None,
    output_path=None,
    video_files=None
):
    if video_paths is None:
        video_paths = video_files

    videos = validate_files(video_paths, "video")
    prepare_output(output_path)

    concat_list = create_concat_list(
        videos, output_path, "video"
    )

    try:
        run_ffmpeg([
            FFMPEG, "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_list,
            "-c", "copy",
            "-movflags", "+faststart",
            output_path
        ])
    finally:
        if os.path.exists(concat_list):
            os.remove(concat_list)

    return output_path


def concatenate_audio(
    audio_paths=None,
    output_path=None,
    audio_files=None
):
    """Join narration clips as one continuous encoded audio stream.

    Decode each source before concatenation so MP3 encoder delay/padding
    at individual scene boundaries cannot create audible gaps.
    """
    if audio_paths is None:
        audio_paths = audio_files

    audios = validate_files(audio_paths, "audio")
    prepare_output(output_path)

    command = [FFMPEG, "-y"]
    filters = []
    for index, path in enumerate(audios):
        command.extend(["-i", path])
        filters.append(
            f"[{index}:a:0]"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"asetpts=PTS-STARTPTS[a{index}]"
        )

    inputs = "".join(f"[a{index}]" for index in range(len(audios)))
    filters.append(
        f"{inputs}concat=n={len(audios)}:v=0:a=1[outa]"
    )
    command.extend([
        "-filter_complex", ";".join(filters),
        "-map", "[outa]",
        "-c:a", "libmp3lame",
        "-q:a", "2",
        "-ar", "48000",
        "-ac", "2",
        output_path,
    ])
    run_ffmpeg(command)

    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Narration concatenation produced no audio file.")

    return output_path


def mux_audio(video_path, audio_path, output_path):
    """Combine video and narration audio."""

    if not os.path.isfile(video_path):
        raise FileNotFoundError(video_path)

    if not os.path.isfile(audio_path):
        raise FileNotFoundError(audio_path)

    prepare_output(output_path)

    run_ffmpeg([
        FFMPEG, "-y",
        "-i", video_path,
        "-i", audio_path,
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        output_path
    ])

    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Muxing finished but the output video is missing or empty.")

    probe = subprocess.run(
        [FFMPEG, "-i", output_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if "Audio:" not in probe.stderr:
        raise RuntimeError(
            "The rendered MP4 has no detectable audio stream. "
            "Check the narration file and FFmpeg muxing step."
        )

    return output_path


def _ass_time(seconds):
    value = max(0.0, float(seconds))
    hours = int(value // 3600)
    minutes = int((value % 3600) // 60)
    whole = int(value % 60)
    centiseconds = int(round((value - int(value)) * 100))
    if centiseconds >= 100:
        whole += 1
        centiseconds = 0
    return f"{hours}:{minutes:02d}:{whole:02d}.{centiseconds:02d}"


def _scene_brightness(video_path, duration):
    """Sample one representative frame and return its mean luminance."""
    import tempfile
    from PIL import Image, ImageStat

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as temp:
        frame_path = temp.name
    try:
        seek = max(0.0, min(float(duration) * 0.35, max(0.0, float(duration) - 0.1)))
        result = subprocess.run(
            [FFMPEG, "-y", "-ss", str(seek), "-i", video_path,
             "-frames:v", "1", "-vf", "scale=96:96", frame_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            check=False,
        )
        if result.returncode != 0 or not os.path.isfile(frame_path):
            return 90.0
        with Image.open(frame_path) as image:
            return ImageStat.Stat(image.convert("L")).mean[0]
    finally:
        if os.path.exists(frame_path):
            os.remove(frame_path)


def _write_adaptive_ass(subtitle_path, output_path, scene_video_paths, scene_durations, width, height):
    """Create per-caption ASS styling using scene brightness and caption length."""
    import re

    base_size = max(28, min(58, int(height * 0.026)))
    brightness = []
    for index, path in enumerate(scene_video_paths or []):
        duration = scene_durations[index] if index < len(scene_durations) else 1.0
        brightness.append(_scene_brightness(path, duration))

    with open(subtitle_path, "r", encoding="utf-8-sig") as source:
        raw = source.read().strip()
    blocks = re.split(r"\n\s*\n", raw)
    events = []
    offsets = []
    total = 0.0
    for duration in (scene_durations or []):
        offsets.append(total)
        total += float(duration)

    for block in blocks:
        lines = block.strip().splitlines()
        if len(lines) < 3 or " --> " not in lines[1]:
            continue
        start_text, end_text = lines[1].split(" --> ", 1)

        def parse_srt(value):
            hours, minutes, rest = value.replace(",", ".").split(":")
            return int(hours) * 3600 + int(minutes) * 60 + float(rest)

        start = parse_srt(start_text)
        end = parse_srt(end_text)
        scene_index = 0
        for idx, offset in enumerate(offsets):
            if start >= offset:
                scene_index = idx
            else:
                break
        light_bg = brightness[scene_index] >= 132 if scene_index < len(brightness) else False
        # ASS colours are encoded as AABBGGRR.
        text_colour = "&H005B1F0B" if light_bg else "&H0000D7FF"
        outline_colour = "&H00FFFFFF" if light_bg else "&H00000000"
        caption = "\\N".join(lines[2:]).replace("{", "(").replace("}", ")")
        length = max(len(line) for line in lines[2:])
        font_size = int(base_size * (0.88 if length > 28 else (1.08 if length < 15 else 1.0)))
        override = (
            "{\\c" + text_colour
            + "&\\3c" + outline_colour
            + "&\\fs" + str(font_size) + "}"
        )
        events.append(
            "Dialogue: 0," + _ass_time(start) + "," + _ass_time(end)
            + ",Default,,0,0,0,," + override + caption
        )

    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: " + str(width)
        + "\nPlayResY: " + str(height)
        + "\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Noto Sans Devanagari," + str(base_size)
        + ",&H0000D7FF,&H000000FF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,3,1.2,2,80,80,"
        + str(max(55, int(height * 0.075))) + ",1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    with open(output_path, "w", encoding="utf-8") as output:
        output.write(header + "\n".join(events) + "\n")
    return output_path


def burn_captions(
    video_path,
    subtitle_path,
    output_path,
    scene_video_paths=None,
    scene_durations=None,
):
    """Burn scene-aware, coloured captions with adaptive size and contrast."""
    if not os.path.isfile(video_path):
        raise FileNotFoundError(video_path)
    if not os.path.isfile(subtitle_path):
        raise FileNotFoundError(subtitle_path)
    prepare_output(output_path)

    probe = subprocess.run(
        [FFMPEG, "-i", video_path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    match = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", probe.stderr)
    width, height = (int(match.group(1)), int(match.group(2))) if match else (1080, 1920)

    ass_path = os.path.splitext(output_path)[0] + ".ass"
    if scene_video_paths and scene_durations:
        subtitle_input = _write_adaptive_ass(
            subtitle_path, ass_path, scene_video_paths, scene_durations, width, height
        )
        subtitle_filter = f"ass='{os.path.abspath(subtitle_input).replace(chr(92), '/')}'"
    else:
        font_size = max(28, min(58, int(height * 0.026)))
        def escape_path(path):
            path = os.path.abspath(path).replace("\\", "/")
            for char in ("\\", ":", "'", ",", "[", "]"):
                path = path.replace(char, "\\" + char)
            return path
        subtitle = escape_path(subtitle_path)
        fonts = escape_path(FONT_DIR)
        style = (
            "FontName=Noto Sans Devanagari,"
            f"FontSize={font_size},Bold=1,"
            "PrimaryColour=&H0000D7FF,OutlineColour=&H00000000,"
            "BorderStyle=1,Outline=3,Shadow=1.2,Alignment=2,"
            "MarginL=80,MarginR=80,MarginV=150,WrapStyle=2"
        )
        subtitle_filter = (
            f"subtitles=filename='{subtitle}'"
            f":fontsdir='{fonts}':force_style='{style}'"
        )

    run_ffmpeg([
        FFMPEG, "-y",
        "-i", video_path,
        "-vf", subtitle_filter,
        "-map", "0:v:0",
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-movflags", "+faststart",
        output_path
    ])
    return output_path


def normalize_video(
    input_path,
    output_path,
    width=1080,
    height=1920,
    fps=30
):
    """Normalize video dimensions, frame rate and encoding."""

    if not os.path.isfile(input_path):
        raise FileNotFoundError(input_path)

    prepare_output(output_path)

    video_filter = (
        f"scale={width}:{height}:"
        "force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
    )

    run_ffmpeg([
        FFMPEG, "-y",
        "-i", input_path,
        "-vf", video_filter,
        "-r", str(fps),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        output_path
    ])

    return output_path


def loop_video_to_duration(input_path, output_path, duration, width=1080, height=1920, fps=30):
    """Loop a stock/generated clip to narration length and normalize its format."""
    if not os.path.isfile(input_path):
        raise FileNotFoundError(input_path)
    prepare_output(output_path)
    # Preserve the entire stock-video frame instead of center-cropping it.
    # Letterbox/pillarbox areas are filled with black where aspect ratios differ.
    video_filter = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"fps={fps},setsar=1,format=yuv420p"
    )
    run_ffmpeg([
        FFMPEG, "-y",
        "-stream_loop", "-1",
        "-i", input_path,
        "-t", str(max(float(duration), 0.1)),
        "-vf", video_filter,
        "-an",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        output_path,
    ])
    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Could not prepare the stock/AI video clip.")
    return output_path



# ============================================================
# THUMBNAIL GENERATION
# ============================================================

def _fit_thumbnail_image(image, width, height):
    """Crop an image to the requested thumbnail aspect ratio."""
    from PIL import ImageOps
    image = image.convert("RGB")
    return ImageOps.fit(
        image,
        (int(width), int(height)),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.45),
    )


def _draw_thumbnail_title(image, title):
    """Add a readable title panel while preserving the image."""
    if not title or not title.strip():
        return image

    from PIL import Image, ImageDraw, ImageFont

    image = image.convert("RGBA")
    width, height = image.size
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # A subtle dark panel gives text contrast without covering the subject.
    panel_top = int(height * 0.67)
    draw.rectangle(
        (0, panel_top, width, height),
        fill=(0, 0, 0, 155),
    )

    font_candidates = [
        os.path.join(FONT_DIR, "NotoSansDevanagari-Bold.ttf"),
        os.path.join(FONT_DIR, "NotoSansDevanagari-Regular.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    font_path = next((p for p in font_candidates if os.path.isfile(p)), None)

    font_size = max(28, int(height * 0.075))
    font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()
    max_width = int(width * 0.88)
    words = title.strip().split()
    lines = []
    current = ""

    for word in words:
        candidate = (current + " " + word).strip()
        if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)

    # Keep the title within the lower third; shrink if it wraps too much.
    while len(lines) > 3 and font_size > 22:
        font_size -= 3
        font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()
        lines = []
        current = ""
        for word in words:
            candidate = (current + " " + word).strip()
            if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)

    line_heights = [
        draw.textbbox((0, 0), line, font=font)[3] - draw.textbbox((0, 0), line, font=font)[1]
        for line in lines
    ]
    total_height = sum(line_heights) + max(0, len(lines) - 1) * int(font_size * 0.16)
    y = max(panel_top + 8, height - total_height - int(height * 0.045))

    for line, line_height in zip(lines, line_heights):
        bbox = draw.textbbox((0, 0), line, font=font, stroke_width=2)
        text_width = bbox[2] - bbox[0]
        x = max(12, (width - text_width) // 2)
        draw.text(
            (x, y),
            line,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=2,
            stroke_fill=(0, 0, 0, 230),
        )
        y += line_height + int(font_size * 0.16)

    return Image.alpha_composite(image, overlay).convert("RGB")


def create_thumbnail_from_image(
    image_path,
    output_path,
    width=1280,
    height=720,
    title="",
):
    """Create a correctly sized PNG thumbnail from a still image."""
    from PIL import Image

    if not os.path.isfile(image_path):
        raise FileNotFoundError(image_path)
    prepare_output(output_path)
    with Image.open(image_path) as source:
        image = _fit_thumbnail_image(source, width, height)
    image = _draw_thumbnail_title(image, title)
    image.save(output_path, format="PNG", optimize=True)
    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Thumbnail image was not created.")
    return output_path


def create_thumbnail_from_video(
    video_path,
    output_path,
    width=1280,
    height=720,
    title="",
):
    """Extract a representative frame and format it as a PNG thumbnail."""
    import tempfile
    from PIL import Image

    if not os.path.isfile(video_path):
        raise FileNotFoundError(video_path)
    prepare_output(output_path)

    probe = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    try:
        duration = max(0.0, float(probe.stdout.strip()))
    except (TypeError, ValueError):
        duration = 0.0
    seek_seconds = max(0.0, min(duration * 0.2, max(0.0, duration - 0.1)))

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as temp:
        frame_path = temp.name
    try:
        run_ffmpeg([
            FFMPEG, "-y",
            "-ss", str(seek_seconds),
            "-i", video_path,
            "-frames:v", "1",
            "-q:v", "2",
            frame_path,
        ])
        with Image.open(frame_path) as source:
            image = _fit_thumbnail_image(source, width, height)
        image = _draw_thumbnail_title(image, title)
        image.save(output_path, format="PNG", optimize=True)
    finally:
        if os.path.exists(frame_path):
            os.remove(frame_path)

    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Automatic thumbnail extraction failed.")
    return output_path



# ============================================================
# NOVA TRAIL LAB X CHANNEL BRANDING
# ============================================================

def _escape_filter_path(path):
    """Escape a filesystem path for an FFmpeg filter argument."""
    return os.path.abspath(path).replace("\\", "/").replace(":", r"\\:").replace("'", r"\\'")


def _create_animated_novatrail_logo(frame_dir, size=360, fps=24, duration=3.0):
    """Render transparent animated electric-orbit logo frames with Pillow."""
    import math
    from PIL import Image, ImageDraw, ImageFilter

    os.makedirs(frame_dir, exist_ok=True)
    total_frames = max(1, int(fps * duration))
    center = size // 2
    for frame in range(total_frames):
        phase = frame / total_frames
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        d = ImageDraw.Draw(image)
        pulse = 0.88 + 0.12 * math.sin(phase * math.tau * 2)
        radius = int(size * (0.34 + 0.012 * math.sin(phase * math.tau)))
        line = max(3, int(size * 0.018))
        bbox = (center-radius, center-radius, center+radius, center+radius)
        start_angle = -90 + phase * 360
        gd.arc(bbox, start=start_angle, end=start_angle + 285, fill=(30, 190, 255, 210), width=line * 4)
        gd.ellipse((center-radius-line, center-radius-line, center+radius+line, center+radius+line),
                   outline=(20, 130, 255, 110), width=line * 2)
        # A sharp, angular electric N mark.
        s = size
        points = [
            (int(s*.35), int(s*.68)), (int(s*.48), int(s*.28)),
            (int(s*.56), int(s*.28)), (int(s*.48), int(s*.49)),
            (int(s*.66), int(s*.49)), (int(s*.43), int(s*.75)),
            (int(s*.49), int(s*.56)), (int(s*.34), int(s*.56)),
        ]
        gd.polygon(points, fill=(0, 185, 255, 235))
        glow = glow.filter(ImageFilter.GaussianBlur(max(4, int(size*.035))))
        image = Image.alpha_composite(image, glow)
        d = ImageDraw.Draw(image)
        d.arc(bbox, start=start_angle, end=start_angle + 285,
              fill=(120, 235, 255, int(220*pulse)), width=line)
        d.polygon(points, fill=(225, 250, 255, 255))
        # Orbiting energy nodes.
        for orbit, speed, dot in ((radius, 1.0, line*1.4), (int(radius*.82), -1.35, line)):
            angle = math.radians(phase * 360 * speed - 90)
            px = center + int(orbit * math.cos(angle))
            py = center + int(orbit * math.sin(angle))
            d.ellipse((px-dot, py-dot, px+dot, py+dot), fill=(125, 235, 255, 245))
        image.save(os.path.join(frame_dir, f"frame_{frame:03d}.png"), optimize=True)


def apply_channel_branding(
    input_path,
    output_path,
    brand_name="NOVA TRAIL LAB X",
    tagline="EXPLORE • DISCOVER • INNOVATE",
    watermark=True,
    intro=True,
    outro=True,
):
    """Apply an animated electric-orbit emblem, brand titles, watermark and outro."""
    if not os.path.isfile(input_path):
        raise FileNotFoundError(input_path)
    prepare_output(output_path)

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", input_path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    try:
        duration = max(0.1, float(probe.stdout.strip()))
    except (TypeError, ValueError):
        duration = 0.1

    import tempfile
    temp_paths = []
    filters = []
    font_candidates = [
        os.path.join(FONT_DIR, "NotoSansDevanagari-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    font_path = next((p for p in font_candidates if os.path.isfile(p)), None)
    font_option = f":fontfile='{_escape_filter_path(font_path)}'" if font_path else ""

    def make_textfile(value):
        handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".txt", delete=False)
        handle.write(str(value))
        handle.close()
        temp_paths.append(handle.name)
        return _escape_filter_path(handle.name)

    try:
        if watermark:
            watermark_file = make_textfile(brand_name)
            filters.append(
                "drawtext=textfile='" + watermark_file + "'" + font_option
                + ":fontcolor=0x65DFFF@0.88:fontsize=h*0.022"
                + ":box=1:boxcolor=black@0.30:boxborderw=10"
                + ":x=w-tw-w*0.035:y=h*0.035"
            )

        if intro:
            tagline_file = make_textfile(tagline)
            filters.extend([
                "drawtext=text='" + brand_name.replace("'", r"\'") + "'" + font_option
                + ":fontcolor=white:fontsize=h*0.052:borderw=3:bordercolor=black@0.75"
                + ":x=(w-tw)/2:y=h*0.70"
                + ":alpha='if(lt(t,0.35),t/0.35,if(lt(t,2.55),1,(3-t)/0.45))'"
                + ":enable='between(t,0,3)'",
                "drawtext=textfile='" + tagline_file + "'" + font_option
                + ":fontcolor=0x65DFFF:fontsize=h*0.021:borderw=2:bordercolor=black@0.70"
                + ":x=(w-tw)/2:y=h*0.79"
                + ":alpha='if(lt(t,0.65),(t-0.35)/0.30,if(lt(t,2.55),1,(3-t)/0.45))'"
                + ":enable='between(t,0.35,3)'",
            ])

        if outro:
            title_file = make_textfile(brand_name)
            outro_file = make_textfile("SUBSCRIBE FOR MORE")
            start = max(0.0, duration - 3.2)
            filters.extend([
                "drawtext=textfile='" + title_file + "'" + font_option
                + ":fontcolor=white:fontsize=h*0.052:borderw=3:bordercolor=black@0.75"
                + ":x=(w-tw)/2:y=(h-th)/2-h*0.025"
                + f":enable='between(t,{start:.3f},{duration:.3f})'",
                "drawtext=textfile='" + outro_file + "'" + font_option
                + ":fontcolor=0x65DFFF:fontsize=h*0.026:borderw=2:bordercolor=black@0.70"
                + ":x=(w-tw)/2:y=(h+th)/2+h*0.035"
                + f":enable='between(t,{start:.3f},{duration:.3f})'",
            ])

        if intro:
            frame_dir = tempfile.mkdtemp(prefix="novatrail_logo_")
            temp_paths.append(frame_dir)
            _create_animated_novatrail_logo(frame_dir, size=360, fps=24, duration=3.0)
            pattern = os.path.join(frame_dir, "frame_%03d.png")
            filter_chain = (
                "[0:v]format=rgba[logo];"
                "[1:v][logo]overlay=x=(W-w)/2:y=H*0.13:eof_action=pass:format=auto[branded]"
                + (";[branded]" + ",".join(filters) + "[vout]" if filters else ";[branded]null[vout]")
            )
            command = [
                FFMPEG, "-y", "-framerate", "24", "-start_number", "0",
                "-i", pattern, "-i", input_path,
                "-filter_complex", filter_chain,
                "-map", "[vout]", "-map", "1:a?",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                "-pix_fmt", "yuv420p", "-c:a", "copy",
                "-movflags", "+faststart", output_path,
            ]
        else:
            if not filters:
                import shutil
                shutil.copy2(input_path, output_path)
                return output_path
            command = [
                FFMPEG, "-y", "-i", input_path, "-vf", ",".join(filters),
                "-map", "0:v:0", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                "-pix_fmt", "yuv420p", "-c:a", "copy",
                "-movflags", "+faststart", output_path,
            ]
        run_ffmpeg(command)
    finally:
        for path in temp_paths:
            if os.path.isdir(path):
                import shutil
                shutil.rmtree(path, ignore_errors=True)
            elif os.path.exists(path):
                os.remove(path)

    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Branded video output is missing or empty.")
    return output_path


def append_attribution_cards(input_path, output_path, assets, seconds_per_card=7):
    """Append readable, burned-in media-credit cards to the finished video.

    Credits are included for every selected stock asset, not only assets whose
    provider normally requires attribution. Each card shows the asset credit,
    source page, and licence information when available.
    """
    import tempfile
    import textwrap
    from PIL import Image, ImageDraw, ImageFont

    if not os.path.isfile(input_path):
        raise FileNotFoundError(input_path)
    if not assets:
        import shutil
        shutil.copy2(input_path, output_path)
        return output_path

    # Keep one credit entry per distinct selected asset.
    unique_assets = []
    seen = set()
    for asset in assets:
        key = (
            str(asset.get("provider", "")),
            str(asset.get("id", "")),
            str(asset.get("page_url", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        unique_assets.append(asset)

    probe = subprocess.run(
        [FFMPEG, "-i", input_path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    match = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", probe.stderr)
    width, height = (int(match.group(1)), int(match.group(2))) if match else (1080, 1920)
    has_audio = "Audio:" in probe.stderr

    font_candidates = [
        os.path.join(FONT_DIR, "NotoSansDevanagari-Bold.ttf"),
        os.path.join(FONT_DIR, "NotoSansDevanagari-Regular.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    bold_candidates = [
        os.path.join(FONT_DIR, "NotoSansDevanagari-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    def load_font(candidates, size, fallback=None):
        """Load the first usable font; ignore corrupt/unsupported font files."""
        for candidate in candidates:
            if not candidate or not os.path.isfile(candidate):
                continue
            try:
                return ImageFont.truetype(candidate, size)
            except (OSError, ValueError):
                continue
        if fallback is not None:
            return fallback
        return ImageFont.load_default()

    font_size = max(20, min(34, int(height * 0.019)))
    title_size = max(34, min(58, int(height * 0.035)))
    regular_font = load_font(font_candidates, font_size)
    bold_font = load_font(bold_candidates, font_size, fallback=regular_font)
    title_font = load_font(bold_candidates, title_size, fallback=bold_font)

    def wrap_pixels(draw, value, font, max_width):
        words = str(value or "").split()
        if not words:
            return [""]
        result, current = [], ""
        for word in words:
            candidate = (current + " " + word).strip()
            if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
                current = candidate
                continue
            if current:
                result.append(current)
                current = ""
            # Split unusually long URLs/tokens so they remain visible.
            chunk = ""
            for char in word:
                candidate = chunk + char
                if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
                    chunk = candidate
                else:
                    if chunk:
                        result.append(chunk)
                    chunk = char
            current = chunk
        if current:
            result.append(current)
        return result

    temp_dir = tempfile.mkdtemp(prefix="novatrail_credits_")
    try:
        # Two assets per card keeps source and licence details readable.
        pages = [unique_assets[i:i + 2] for i in range(0, len(unique_assets), 2)]
        card_paths = []
        for page_number, page_assets in enumerate(pages, start=1):
            image = Image.new("RGB", (width, height), (7, 14, 30))
            draw = ImageDraw.Draw(image)
            margin_x = int(width * 0.075)
            max_text_width = width - 2 * margin_x
            y = int(height * 0.075)

            draw.text((margin_x, y), "MEDIA CREDITS", font=title_font, fill=(101, 223, 255))
            y += int(title_size * 1.65)
            draw.text(
                (margin_x, y),
                f"Sources used in this NovaTrail video  •  {page_number}/{len(pages)}",
                font=regular_font, fill=(220, 230, 245),
            )
            y += int(font_size * 2.2)

            for asset_index, asset in enumerate(page_assets, start=1):
                provider = asset.get("provider") or "Stock media"
                title = asset.get("tags") or asset.get("title") or f"{asset.get('media_type', 'media').title()} asset"
                attribution = asset.get("attribution") or asset.get("creator") or "Creator information not supplied by provider"
                source_url = asset.get("page_url") or "Source page not supplied"
                licence = asset.get("licence") or "See the original source page for licence terms"
                licence_url = asset.get("licence_url") or ""

                draw.rounded_rectangle(
                    (margin_x - 12, y - 10, width - margin_x + 12, min(height - int(height * 0.06), y + int(height * 0.36))),
                    radius=18, fill=(17, 31, 55), outline=(45, 83, 120), width=2,
                )
                block_top = y
                fields = [
                    (f"{asset_index}. {provider} — {title}", bold_font, (101, 223, 255)),
                    ("Credit: " + str(attribution), regular_font, (245, 247, 250)),
                    ("Source: " + str(source_url), regular_font, (210, 225, 245)),
                    ("Licence: " + str(licence), regular_font, (210, 225, 245)),
                ]
                if licence_url:
                    fields.append(("Licence link: " + str(licence_url), regular_font, (160, 205, 255)))

                for value, font, fill in fields:
                    for line in wrap_pixels(draw, value, font, max_text_width - 36):
                        draw.text((margin_x + 12, y), line, font=font, fill=fill)
                        y += int(font_size * 1.42)
                    y += int(font_size * 0.25)

                y = max(y, block_top + int(height * 0.12)) + int(height * 0.035)
                if y > height - int(height * 0.12) and asset_index < len(page_assets):
                    # This is a defensive fallback for exceptionally long metadata.
                    break

            footer = "Attribution details are included here; verify the original licence before publishing."
            footer_font = load_font(font_candidates, max(16, int(font_size * 0.72)), fallback=regular_font)
            draw.text((margin_x, height - int(height * 0.07)), footer, font=footer_font, fill=(160, 175, 195))
            card_path = os.path.join(temp_dir, f"credit_{page_number:03d}.png")
            image.save(card_path, format="PNG", optimize=True)
            card_paths.append(card_path)

        command = [FFMPEG, "-y", "-i", input_path]
        for card_path in card_paths:
            command.extend([
                "-loop", "1", "-framerate", "30",
                "-t", str(float(seconds_per_card)), "-i", card_path,
            ])

        filters = [
            f"[0:v]fps=30,scale={width}:{height},setsar=1,format=yuv420p[v0]"
        ]
        concat_inputs = ["[v0]"]
        for index in range(len(card_paths)):
            label = f"v{index + 1}"
            filters.append(
                f"[{index + 1}:v]fps=30,scale={width}:{height},setsar=1,format=yuv420p[{label}]"
            )
            concat_inputs.append(f"[{label}]")
        filters.append(
            "".join(concat_inputs)
            + f"concat=n={len(card_paths) + 1}:v=1:a=0[vout]"
        )

        if has_audio:
            total_card_duration = float(seconds_per_card) * len(card_paths)
            filters.append(f"[0:a]apad=pad_dur={total_card_duration:.3f}[aout]")
        command.extend(["-filter_complex", ";".join(filters), "-map", "[vout]"])
        if has_audio:
            command.extend(["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"])
        command.extend([
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", output_path,
        ])
        run_ffmpeg(command)

        if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
            raise RuntimeError("Attribution-card rendering did not produce a video.")
        return output_path
    finally:
        import shutil
        shutil.rmtree(temp_dir, ignore_errors=True)


def add_thumbnail_branding(image_path, brand_name="NOVA TRAIL LAB X"):
    """Add a small, consistent cyan brand label to an exported thumbnail."""
    from PIL import Image, ImageDraw, ImageFont

    if not os.path.isfile(image_path):
        raise FileNotFoundError(image_path)
    with Image.open(image_path) as source:
        image = source.convert("RGBA")
    width, height = image.size
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font_candidates = [
        os.path.join(FONT_DIR, "NotoSansDevanagari-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    font_path = next((p for p in font_candidates if os.path.isfile(p)), None)
    font_size = max(14, int(height * 0.027))
    font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()
    margin = max(8, int(height * 0.025))
    bbox = draw.textbbox((0, 0), brand_name, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    x = max(margin, width - text_width - margin * 2)
    y = margin
    draw.rounded_rectangle(
        (x - margin // 2, y - margin // 2, x + text_width + margin // 2,
         y + text_height + margin // 2),
        radius=max(4, margin // 3), fill=(0, 0, 0, 150),
    )
    draw.text((x, y), brand_name, font=font, fill=(101, 223, 255, 245))
    Image.alpha_composite(image, overlay).convert("RGB").save(image_path, format="PNG", optimize=True)
    return image_path
