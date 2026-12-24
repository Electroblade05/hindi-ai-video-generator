import os
import subprocess

from config import FPS


from media_tools import ffmpeg_path, media_duration

FFMPEG = ffmpeg_path()


def get_media_duration(media_path):
    """
    Get the duration of an audio/video file in seconds.
    """

    if not media_path or not os.path.exists(media_path):
        return 0.0

    command = [
        FFMPEG,
        "-i",
        media_path,
    ]

    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        output = result.stderr

        for line in output.splitlines():

            if "Duration:" in line:

                duration_text = (
                    line.split("Duration:")[1]
                    .split(",")[0]
                    .strip()
                )

                hours, minutes, seconds = (
                    duration_text.split(":")
                )

                return (
                    float(hours) * 3600
                    + float(minutes) * 60
                    + float(seconds)
                )

    except Exception:
        pass

    return 0.0


def _create_keyframe_sequence(image_paths, output_path, duration, width, height):
    """Render AI-generated keyframes as one scene with short dissolves."""
    count = len(image_paths)
    segment = duration / count
    fade = min(0.18, segment * 0.20)
    inputs = []
    filters = []

    for index, path in enumerate(image_paths):
        inputs.extend(["-loop", "1", "-t", str(segment + fade), "-i", path])
        # Keep the complete source image visible. Use a softly blurred,
        # frame-filling copy behind a contain-scaled foreground image.
        filters.append(
            f"[{index}:v]split=2[bgraw{index}][fgraw{index}];"
            f"[bgraw{index}]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},boxblur=18:8[bg{index}];"
            f"[fgraw{index}]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"setsar=1[fg{index}];"
            f"[bg{index}][fg{index}]overlay=(W-w)/2:(H-h)/2,"
            f"fps={FPS},setsar=1,format=yuv420p[v{index}]"
        )

    current = "v0"
    for index in range(1, count):
        output = f"x{index}"
        offset = segment * index
        filters.append(
            f"[{current}][v{index}]xfade=transition=fade:duration={fade:.3f}:"
            f"offset={offset:.3f}[{output}]"
        )
        current = output

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    command = [
        FFMPEG, "-y", *inputs,
        "-filter_complex", ";".join(filters),
        "-map", f"[{current}]",
        "-t", str(duration),
        "-an", "-c:v", "libx264", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-r", str(FPS), output_path,
    ]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError("FFmpeg failed while assembling keyframes.\n" + result.stderr[-4000:])
    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Keyframe sequence render produced no video.")
    return output_path


def create_motion_scene(
    image_path,
    output_path,
    duration,
    width=1080,
    height=1920,
    zoom_start=1.0,
    zoom_end=1.04,
    effect="zoom_in",
    image_paths=None,
):
    """
    Create a vertical 9:16 animated video
    from a still image using a slow zoom effect.
    """

    sequence = image_paths or [image_path]
    sequence = [path for path in sequence if path and os.path.isfile(path)]
    if not sequence:
        raise FileNotFoundError("No valid scene images were supplied.")

    duration = max(float(duration), 0.1)

    if len(sequence) > 1:
        return _create_keyframe_sequence(sequence, output_path, duration, width, height)

    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Image not found: {image_path}")

    total_frames = max(int(duration * FPS), 1)

    if effect == "zoom_out":
        zoom_start, zoom_end = 1.02, 1.0

    elif effect in ("pan_left", "pan_right"):
        zoom_start = zoom_end = 1.02

    elif effect != "zoom_in":
        raise ValueError(f"Unsupported motion effect: {effect}")

    zoom_step = (
        (zoom_end - zoom_start) / (total_frames - 1)
        if total_frames > 1 else 0
    )

    zoom_expression = (
        f"min({zoom_start}+{zoom_step:.8f}*on,{zoom_end})"
    )

    denominator = max(total_frames - 1, 1)

    if effect == "pan_left":
        x_expression = (
            f"(iw-iw/zoom)*(1-on/{denominator})"
        )
    elif effect == "pan_right":
        x_expression = (
            f"(iw-iw/zoom)*(on/{denominator})"
        )
    else:
        x_expression = "iw/2-(iw/zoom/2)"

    output_directory = os.path.dirname(
        os.path.abspath(output_path)
    )
    os.makedirs(output_directory, exist_ok=True)

    # Fit the entire source frame before applying only a very subtle zoom.
    # This prevents embedded labels, timelines and edge text from being cropped.
    video_filter = (
        f"scale={width}:{height}:"
        "force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"zoompan="
        f"z='{zoom_expression}':"
        f"x='{x_expression}':"
        f"y='ih/2-(ih/zoom/2)':"
        f"d={total_frames}:"
        f"s={width}x{height}:"
        f"fps={FPS}"
    )
    
    command = [
        FFMPEG,
        "-y",
        "-loop",
        "1",
        "-i",
        image_path,
        "-t",
        str(duration),
        "-vf",
        video_filter,
        "-r",
        str(FPS),
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        output_path,
    ]

    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    if result.returncode != 0:

        raise RuntimeError(
            "FFmpeg failed while creating the motion scene.\n\n"
            + result.stderr[-4000:]
        )

    if not os.path.exists(output_path):

        raise RuntimeError(
            "FFmpeg completed, but the output video "
            "was not created."
        )

    return output_path


def create_motion_scene_landscape(
    image_path,
    output_path,
    duration,
    width=1920,
    height=1080,
    zoom_start=1.0,
    zoom_end=1.08,
):
    """
    Create a 16:9 animated video
    from a still image using a slow zoom effect.
    """

    if not os.path.exists(image_path):
        raise FileNotFoundError(
            f"Image not found: {image_path}"
        )

    duration = max(float(duration), 0.1)

    total_frames = max(
        int(duration * FPS),
        1,
    )

    if total_frames > 1:

        zoom_step = (
            zoom_end - zoom_start
        ) / (total_frames - 1)

    else:

        zoom_step = 0

    zoom_expression = (
        f"min("
        f"{zoom_start}+"
        f"{zoom_step:.8f}*on,"
        f"{zoom_end}"
        f")"
    )

    output_directory = os.path.dirname(
        os.path.abspath(output_path)
    )

    os.makedirs(
        output_directory,
        exist_ok=True,
    )

    video_filter = (
        f"scale={width}:{height}:"
        f"force_original_aspect_ratio=increase,"
        f"crop={width}:{height},"
        f"zoompan="
        f"z='{zoom_expression}':"
        f"x='iw/2-(iw/zoom/2)':"
        f"y='ih/2-(ih/zoom/2)':"
        f"d={total_frames}:"
        f"s={width}x{height}:"
        f"fps={FPS}"
    )

    command = [
        FFMPEG,
        "-y",
        "-loop",
        "1",
        "-i",
        image_path,
        "-t",
        str(duration),
        "-vf",
        video_filter,
        "-r",
        str(FPS),
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        output_path,
    ]

    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    if result.returncode != 0:

        raise RuntimeError(
            "FFmpeg failed while creating the landscape motion scene.\n\n"
            + result.stderr[-4000:]
        )

    if not os.path.exists(output_path):

        raise RuntimeError(
            "FFmpeg completed, but the output video "
            "was not created."
        )

    return output_path


def create_procedural_scene(prompt, output_path, duration, width=1080, height=1920):
    """Create a self-contained explanatory motion graphic without APIs or downloaded media."""
    import math
    import os
    import re
    from PIL import Image, ImageDraw, ImageFont

    width = max(320, int(width))
    height = max(320, int(height))
    image = Image.new("RGB", (width, height), (5, 13, 29))
    draw = ImageDraw.Draw(image)

    # Subtle vertical gradient and technical grid.
    for y in range(height):
        blend = y / max(height - 1, 1)
        color = (
            int(5 + 7 * blend),
            int(13 + 15 * blend),
            int(29 + 25 * blend),
        )
        draw.line((0, y, width, y), fill=color)
    grid_step = max(36, width // 18)
    for x in range(0, width, grid_step):
        draw.line((x, 0, x, height), fill=(17, 38, 61), width=1)
    for y in range(0, height, grid_step):
        draw.line((0, y, width, y), fill=(17, 38, 61), width=1)

    center = (width // 2, int(height * 0.39))
    radius = int(min(width, height) * 0.19)
    # Abstract orbital rings and nodes make the fallback look intentional,
    # without pretending to be documentary footage of the requested subject.
    for scale, color, line_width in (
        (1.0, (43, 155, 205), max(2, width // 500)),
        (1.28, (29, 91, 139), max(1, width // 700)),
        (1.55, (24, 65, 104), max(1, width // 800)),
    ):
        r = int(radius * scale)
        draw.ellipse(
            (center[0] - r, center[1] - r, center[0] + r, center[1] + r),
            outline=color, width=line_width,
        )
    draw.ellipse(
        (center[0] - radius // 2, center[1] - radius // 2,
         center[0] + radius // 2, center[1] + radius // 2),
        fill=(16, 75, 112), outline=(105, 220, 255), width=max(2, width // 400),
    )
    for index, angle in enumerate((25, 145, 255)):
        orbit = int(radius * (1.28 if index != 1 else 1.55))
        radians = math.radians(angle)
        px = center[0] + int(orbit * math.cos(radians))
        py = center[1] + int(orbit * math.sin(radians))
        dot = max(5, width // 100)
        draw.ellipse((px-dot, py-dot, px+dot, py+dot), fill=(111, 226, 255))

    regular_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    bold_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]
    def load_font(candidates, size):
        for candidate in candidates:
            try:
                return ImageFont.truetype(candidate, size)
            except (OSError, ValueError):
                continue
        return ImageFont.load_default()

    margin = int(width * 0.09)
    title_size = max(28, int(width * 0.075))
    title_font = load_font(bold_candidates, title_size)
    body_font = load_font(regular_candidates, max(18, int(width * 0.031)))
    small_font = load_font(bold_candidates, max(14, int(width * 0.022)))

    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'/-]*", str(prompt or "Science and technology"))
    title = " ".join(words[:9]) or "Science and technology"
    max_text_width = width - 2 * margin
    lines = []
    current = ""
    for word in title.split():
        candidate = (current + " " + word).strip()
        if draw.textbbox((0, 0), candidate, font=title_font)[2] <= max_text_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    title_y = int(height * 0.68)
    draw.text((margin, title_y), "NOVATRAIL • VISUAL EXPLAINER",
              font=small_font, fill=(100, 215, 255))
    title_y += int(height * 0.055)
    for line in lines[:4]:
        draw.text((margin, title_y), line, font=title_font, fill=(242, 248, 255))
        title_y += int(title_size * 1.25)
    draw.text((margin, int(height * 0.91)),
              "Illustrative graphic • not source footage",
              font=body_font, fill=(150, 180, 205))

    still_path = os.path.splitext(output_path)[0] + "_procedural.png"
    os.makedirs(os.path.dirname(os.path.abspath(still_path)), exist_ok=True)
    image.save(still_path, format="PNG", optimize=True)
    return create_motion_scene(
        image_path=still_path,
        image_paths=[still_path],
        output_path=output_path,
        duration=max(float(duration), 0.5),
        width=width,
        height=height,
        effect="zoom_in",
    )
