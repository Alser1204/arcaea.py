import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path

TARGET_LUFS = -18.0   # 目標ラウドネス。小さくするほど静かになる
TRUE_PEAK = -1.5
LRA = 11.0


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


def normalize_audio(file_data: bytes, filename: str):
    """
    音声をラウドネス正規化し、(正規化後のbytes, 新しいファイル名) を返す。
    2パス方式：1回目で測定、2回目で補正して mp3 に出力する。
    失敗した場合は例外を投げる。
    """

    suffix = Path(filename).suffix or ".bin"

    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "input" + suffix)
        dst = os.path.join(tmp, "output.mp3")

        with open(src, "wb") as f:
            f.write(file_data)

        base = f"loudnorm=I={TARGET_LUFS}:TP={TRUE_PEAK}:LRA={LRA}"

        # 1パス目：測定のみ
        r = _run([
            "ffmpeg", "-hide_banner", "-nostdin",
            "-i", src, "-vn",
            "-af", base + ":print_format=json",
            "-f", "null", "-",
        ])

        m = re.search(r'\{[^{}]*"input_i"[^{}]*\}', r.stderr, re.S)
        if r.returncode != 0 or not m:
            raise RuntimeError("音量の測定に失敗しました")

        s = json.loads(m.group(0))

        # 無音ファイルなどは測定値が -inf になるため正規化しない
        if not math.isfinite(float(s["input_i"])):
            raise RuntimeError("無音のため正規化できません")

        af = (
            base
            + f":measured_I={s['input_i']}"
            + f":measured_TP={s['input_tp']}"
            + f":measured_LRA={s['input_lra']}"
            + f":measured_thresh={s['input_thresh']}"
            + f":offset={s['target_offset']}"
            + ":linear=true"
        )

        # 2パス目：補正して mp3 で出力
        r = _run([
            "ffmpeg", "-hide_banner", "-nostdin", "-y",
            "-i", src, "-vn",
            "-af", af,
            "-ar", "48000", "-ac", "2",
            "-c:a", "libmp3lame", "-q:a", "2",
            dst,
        ])

        if r.returncode != 0 or not os.path.exists(dst):
            raise RuntimeError("音量の補正に失敗しました")

        with open(dst, "rb") as f:
            data = f.read()

    return data, Path(filename).stem + ".mp3"
