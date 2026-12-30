import io
import wave
from types import SimpleNamespace

import pytest

from utils import audio_transcription
from utils.audio_transcription import transcribe_audio_bytes


def use_segments(monkeypatch, *segments):
    model = SimpleNamespace(transcribe=lambda audio, **options: (iter(segments), SimpleNamespace(duration=2.0)))
    monkeypatch.setattr(audio_transcription, "get_whisper_model", lambda: model)


def test_joins_segments_and_flags_low_confidence(monkeypatch):
    use_segments(
        monkeypatch,
        SimpleNamespace(text=" Gasté 25 euros", avg_logprob=-0.9),
        SimpleNamespace(text=" en el mercado. ", avg_logprob=-0.7),
    )
    result = transcribe_audio_bytes(b"audio")
    assert result.text == "Gasté 25 euros en el mercado."
    assert result.avg_logprob == pytest.approx(-0.8) and result.is_low_confidence


def test_audio_without_speech_is_an_error(monkeypatch):
    use_segments(monkeypatch)
    with pytest.raises(ValueError):
        transcribe_audio_bytes(b"audio")


def test_installed_library_decodes_and_drops_silence():
    """Uses the real decoder and voice detector: catches incompatible av releases."""
    from faster_whisper.audio import decode_audio
    from faster_whisper.vad import get_speech_timestamps

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(48000)
        audio.writeframes(bytes(2 * 48000))
    buffer.seek(0)
    samples = decode_audio(buffer)
    assert len(samples) == 16000
    assert get_speech_timestamps(samples) == []
