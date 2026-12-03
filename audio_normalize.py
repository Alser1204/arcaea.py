import math
import os
import re
import subprocess
import tempfile
from pathlib import Path

TARGET_LUFS = -18.0   # 目標ラウドネス。小さくするほど静かになる
PEAK_LIMIT = 0.89     # 約 -1dBFS。これを超えないよう制限する
MAX_GAIN_DB = 20.0    # 極端な増幅を防ぐ上限
MIN_GAIN_DB = -30.0   # 極端な減衰を防ぐ下限

_I_RE = re.compile(r"I:\s+(-?\d+(?:\.\d+)?|-inf)\s+LUFS")


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


def normalize_audio(file_data: bytes, filename: str):
    """
    音声のラウドネスを揃え、(正規化後のbytes, 新しいファイル名) を返す。
    1) ebur128で全体の音量を測定（軽い）
    2) 目標との差分だけゲインをかけ、ピークをリミッターで抑えてmp3出力
    失敗した場合は例外を投げる。
    """

    suffix = Path(filename).suffix or ".bin"

    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "input" + suffix)
        dst = os.path.join(tmp, "output.mp3")

        with open(src, "wb") as f:
            f.write(file_data)

        # 1) 測定
        r = _run([
            "ffmpeg", "-hide_banner", "-nostdin", "-nostats",
            "-i", src, "-vn",
            "-af", "ebur128=framelog=quiet",
            "-f", "null", "-",
        ])

        matches = _I_RE.findall(r.stderr)
        if r.returncode != 0 or not matches:
            raise RuntimeError("音量の測定に失敗しました")

        loudness = float(matches[-1])

        if not math.isfinite(loudness):
            raise RuntimeError("無音のため正規化できません")

        gain = max(MIN_GAIN_DB, min(MAX_GAIN_DB, TARGET_LUFS - loudness))

        # 2) 補正して出力
        af = f"volume={gain:.2f}dB,alimiter=limit={PEAK_LIMIT}:level=0"

        r = _run([
            "ffmpeg", "-hide_banner", "-nostdin", "-y",
            "-i", src, "-vn",
            "-af", af,
            "-ar", "48000", "-ac", "2",
            "-c:a", "libmp3lame", "-q:a", "3",
            dst,
        ])

        if r.returncode != 0 or not os.path.exists(dst):
            raise RuntimeError("音量の補正に失敗しました")

        with open(dst, "rb") as f:
            data = f.read()

    return data, Path(filename).stem + ".mp3"
