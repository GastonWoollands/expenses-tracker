"""
Voice note transcription with Whisper. It runs on this server: the audio is not sent anywhere.
"""

import io
import logging
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from config.transcription import (
    WHISPER_CONFIDENCE_THRESHOLD,
    WHISPER_INITIAL_PROMPT,
    WHISPER_LANGUAGE,
    WHISPER_MODEL,
)

if TYPE_CHECKING:
    from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    avg_logprob: float
    is_low_confidence: bool


@lru_cache(maxsize=1)
def get_whisper_model() -> "WhisperModel":
    """Load the model once. WHISPER_MODEL is a model name or a local directory."""
    # Imported here so that a cold start does not wait for it.
    from faster_whisper import WhisperModel

    started = time.monotonic()
    model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    logger.info("Whisper model loaded in %.1fs", time.monotonic() - started)
    return model


def transcribe_audio_bytes(audio_bytes: bytes) -> TranscriptionResult:
    """Transcribe a voice note in any common format. Raises ValueError if nobody speaks."""
    model = get_whisper_model()
    started = time.monotonic()
    segments, info = model.transcribe(
        io.BytesIO(audio_bytes),
        language=WHISPER_LANGUAGE or None,
        initial_prompt=WHISPER_INITIAL_PROMPT,
        beam_size=1,
        temperature=0,
        condition_on_previous_text=False,
        # Whisper invents sentences out of silence and noise, so they are cut out first.
        vad_filter=True,
    )
    spoken = [s for s in segments if s.text.strip()]  # the work happens while iterating
    logger.info(
        "Voice note transcribed in %.1fs (%.1fs of audio, %d segments)",
        time.monotonic() - started, info.duration, len(spoken),
    )
    if not spoken:
        raise ValueError("No speech in the audio")

    avg_logprob = sum(s.avg_logprob for s in spoken) / len(spoken)
    return TranscriptionResult(
        text=" ".join(s.text.strip() for s in spoken),
        avg_logprob=avg_logprob,
        is_low_confidence=avg_logprob < WHISPER_CONFIDENCE_THRESHOLD,
    )
