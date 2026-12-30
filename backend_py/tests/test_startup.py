import subprocess
import sys
from pathlib import Path


def test_starting_the_api_does_not_load_the_voice_model():
    code = "import sys, main; print([m for m in ('faster_whisper', 'ctranslate2', 'onnxruntime', 'torch') if m in sys.modules])"
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=Path(__file__).parents[1], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr[-1000:]
    assert result.stdout.strip().endswith("[]")
