import json
import uuid

from botocore.exceptions import ClientError

from audio_storage import s3, BUCKET, _storage_lock

PLAYLIST_KEY = "data/playlists.json"


def _load():
    try:
        obj = s3.get_object(Bucket=BUCKET, Key=PLAYLIST_KEY)
        return json.loads(obj["Body"].read().decode("utf-8"))
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound"):
            return []
        raise


def _save(playlists):
    s3.put_object(
        Bucket=BUCKET,
        Key=PLAYLIST_KEY,
        Body=json.dumps(playlists, ensure_ascii=False, indent=2).encode("utf-8"),
        ContentType="application/json",
    )


def _name_taken(playlists, name, exclude_id=None):
    return any(
        p["name"].casefold() == name.casefold() and p["id"] != exclude_id
        for p in playlists
    )


def list_playlists():
    with _storage_lock:
        return _load()


def save_playlist(name, track_ids):
    name = (name or "").strip()
    if not name:
        raise ValueError("プレイリスト名を入力してください")
    with _storage_lock:
        pls = _load()
        if _name_taken(pls, name):
            raise ValueError("同じ名前のプレイリストがすでにあります")
        pl = {"id": uuid.uuid4().hex[:8], "name": name, "track_ids": list(track_ids)}
        pls.append(pl)
        _save(pls)
        return pl


def update_playlist(pid, name, track_ids):
    name = (name or "").strip()
    if not name:
        raise ValueError("プレイリスト名を入力してください")
    with _storage_lock:
        pls = _load()
        for p in pls:
            if p["id"] == pid:
                if _name_taken(pls, name, exclude_id=pid):
                    raise ValueError("同じ名前のプレイリストがすでにあります")
                p["name"] = name
                p["track_ids"] = list(track_ids)
                _save(pls)
                return p
        raise ValueError("プレイリストが見つかりません")


def delete_playlist(pid):
    with _storage_lock:
        pls = _load()
        new = [p for p in pls if p["id"] != pid]
        if len(new) == len(pls):
            return False
        _save(new)
        return True
