import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import yt_dlp
from yt_dlp.utils import DownloadError

MAX_DURATION_SEC = 20 * 60
MAX_FILE_SIZE = 100 * 1024 * 1024


def fetch_audio(url):
    """URLから音声を取得し、(bytes, ファイル名, タイトル) を返す"""

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("http(s)のURLを入力してください")

    with tempfile.TemporaryDirectory() as tmp:
        opts = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(tmp, "%(id)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 30,
            "max_filesize": MAX_FILE_SIZE,
        }

        if os.getenv("YTDLP_COOKIES"):   # cookies.txt のパス（任意）
            opts["cookiefile"] = os.getenv("YTDLP_COOKIES")
        if os.getenv("YTDLP_PROXY"):     # プロキシ（任意）
            opts["proxy"] = os.getenv("YTDLP_PROXY")

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)

                if info.get("_type") == "playlist":
                    raise ValueError("動画1本のURLを指定してください")

                if (info.get("duration") or 0) > MAX_DURATION_SEC:
                    raise ValueError("長さが20分を超える動画は取り込めません")

                info = ydl.extract_info(url, download=True)
                path = ydl.prepare_filename(info)
        except DownloadError as e:
            raise ValueError(f"取得に失敗しました: {str(e)[:150]}")

        if not os.path.exists(path):
            raise ValueError("ファイルを取得できませんでした")

        with open(path, "rb") as f:
            data = f.read()

        return data, Path(path).name, info.get("title") or Path(path).stem

def canonical_url(url):
    """同じ曲を指すURLの表記ゆれを揃える（重複チェック用）"""

    p = urlparse(url.strip())
    host = (p.hostname or "").lower()

    if host.startswith("www."):
        host = host[4:]

    if host == "youtu.be":
        vid = p.path.strip("/").split("/")[0]
        if vid:
            return f"https://www.youtube.com/watch?v={vid}"

    if host in ("youtube.com", "m.youtube.com", "music.youtube.com"):
        qs = parse_qs(p.query)

        if "v" in qs:
            return f"https://www.youtube.com/watch?v={qs['v'][0]}"

        parts = [x for x in p.path.split("/") if x]
        if len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "v"):
            return f"https://www.youtube.com/watch?v={parts[1]}"

    # それ以外のサイトは、クエリ（?si= などの追跡用）を除いて比べる
    return f"https://{host}{p.path.rstrip('/')}"
