import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if "FFMPEG" in os.environ:
    FFMPEG = os.environ["FFMPEG"]
else:
    from imageio_ffmpeg import get_ffmpeg_exe
    FFMPEG = get_ffmpeg_exe()


class EvaluationError(RuntimeError):
    pass
