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


def generate_voice(text, output_path, voice, rate="+0%", pitch="+0Hz", max_attempts=3):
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


generate_hinglish_voice = generate_voice
