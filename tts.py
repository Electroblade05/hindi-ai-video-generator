import os
import re
import asyncio
import random
import time

import edge_tts


async def _generate_voice(text, output_path, voice, rate="+0%", volume="+0%", pitch="+0Hz"):
    communicate = edge_tts.Communicate(
        text=text, voice=voice, rate=rate, volume=volume, pitch=pitch
    )
    await communicate.save(output_path)


def split_narration_chunks(text, max_chars=280):
    """Split long narration at sentence and word boundaries."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    sentences = re.split(r"(?<=[.!?।])\s+", text)
    chunks, current = [], ""
    for sentence in sentences:
        words = sentence.split()
        for word in words:
            candidate = (current + " " + word).strip()
            if current and len(candidate) > max_chars:
                chunks.append(current)
                current = word
            else:
                current = candidate
    if current:
        chunks.append(current)
    return chunks


def _edge_voice(text, output_path, voice, rate="+0%", pitch="+0Hz", max_attempts=3):
    if not text or not text.strip():
        raise ValueError("Narration is empty.")
    directory = os.path.dirname(output_path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    last_error = None
    for attempt in range(max_attempts):
        temp_path = output_path + ".partial.mp3"
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            asyncio.run(_generate_voice(
                text=text, output_path=temp_path, voice=voice,
                rate=rate, pitch=pitch,
            ))
            if not os.path.isfile(temp_path) or os.path.getsize(temp_path) == 0:
                raise RuntimeError("TTS produced an empty audio file.")
            os.replace(temp_path, output_path)
            return output_path
        except Exception as error:
            last_error = error
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass
            if attempt + 1 < max_attempts:
                time.sleep(min(2 ** attempt, 8) + random.uniform(0.2, 0.8))

    raise RuntimeError(
        f"Edge TTS failed after {max_attempts} attempts for voice {voice}: {last_error}"
    ) from last_error


_kokoro_pipeline = None
_kokoro_failed = False

def generate_voice(text, output_path, voice, rate="+0%", pitch="+0Hz", max_attempts=3):
    """Prefer local Kokoro for English; fall back to Edge on failure."""
    global _kokoro_pipeline, _kokoro_failed
    if str(voice).lower().startswith("en-") and not _kokoro_failed:
        import subprocess
        import tempfile
        import warnings
        try:
            # Misaki may try to install this model at runtime if absent.
            import importlib.util
            if importlib.util.find_spec("en_core_web_sm") is None:
                raise RuntimeError("English spaCy model missing; redeploy dependencies")
            from kokoro import KPipeline
            import soundfile as sf
            if _kokoro_pipeline is None:
                _kokoro_pipeline = KPipeline(lang_code="a")
            kokoro_voice = "am_michael" if "guy" in str(voice).lower() else "af_heart"
            speed = max(0.7, min(1.3, 1 + float(str(rate).replace("%", "")) / 100))
            directory = os.path.dirname(output_path) or "."
            os.makedirs(directory, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=directory) as tmp:
                wav = os.path.join(tmp, "voice.wav")
                mp3 = os.path.join(tmp, "voice.mp3")
                import numpy as np
                parts = [np.asarray(audio) for _, _, audio in _kokoro_pipeline(text, voice=kokoro_voice, speed=speed) if audio is not None]
                if not parts:
                    raise RuntimeError("Kokoro returned no audio")
                sf.write(wav, np.concatenate(parts), 24000)
                subprocess.run([__import__("media_tools").ffmpeg_path(), "-y", "-loglevel", "error", "-i", wav, "-codec:a", "libmp3lame", mp3], check=True)
                os.replace(mp3, output_path)
            return output_path
        except Exception as exc:
            _kokoro_failed = True
            _kokoro_pipeline = None
            warnings.warn(f"Kokoro unavailable; using Edge TTS: {exc}")
    return _edge_voice(text, output_path, voice, rate, pitch, max_attempts)

def generate_hinglish_voice(text, output_path, voice, rate="+0%", pitch="+0Hz", max_attempts=3):
    """Generate Hinglish narration directly with Edge TTS, never routing through Kokoro."""
    return _edge_voice(
        text=text,
        output_path=output_path,
        voice=voice,
        rate=rate,
        pitch=pitch,
        max_attempts=max_attempts,
    )
