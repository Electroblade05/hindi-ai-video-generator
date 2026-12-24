"""Portable FFmpeg discovery for hosted and local deployments."""
import re
import shutil
import subprocess
from functools import lru_cache

@lru_cache(maxsize=1)
def ffmpeg_path():
    system = shutil.which("ffmpeg")
    if system:
        return system
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()

def media_duration(path):
    result = subprocess.run([ffmpeg_path(), "-hide_banner", "-i", str(path)],
                            capture_output=True, text=True, timeout=30)
    match = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", result.stderr)
    if not match:
        raise RuntimeError("Could not determine media duration: " + result.stderr[-1000:])
    h, m, s = map(float, match.groups())
    return h * 3600 + m * 60 + s
