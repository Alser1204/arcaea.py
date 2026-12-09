import json
import subprocess


def probe(path):
    """ffprobe で、ファイルのメタデータと音声の情報を取得する"""

    r = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-print_format", "json",
            "-show_format", "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )

    if r.returncode != 0:
        raise RuntimeError("メタデータを読み取れませんでした")

    return json.loads(r.stdout)


def collect_tags(info):
    """format と各ストリームのタグを、小文字のキーでまとめる"""

    tags = {}
    sources = [info.get("format", {})] + info.get("streams", [])

    for src in sources:
        for key, value in (src.get("tags") or {}).items():
            tags.setdefault(key.lower(), str(value))

    return tags


def find_lyrics(tags):
    """歌詞（UNSYNCEDLYRICS / LYRICS / ID3のUSLT）を探す。無ければ None"""

    for name in ("unsyncedlyrics", "unsynced lyrics", "lyrics"):
        text = tags.get(name, "").strip()
        if text:
            return text

    # USLT は、言語付きの "lyrics-eng" などのキーになる
    for key, value in tags.items():
        if key.startswith("lyrics") and value.strip():
            return value.strip()

    return None
