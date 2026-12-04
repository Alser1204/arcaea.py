import json
import uuid

from botocore.exceptions import ClientError

from audio_storage import s3, BUCKET, _storage_lock, normalize_owner, _owner_of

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


def _name_taken(playlists, owner, name, exclude_id=None):
    return any(
        _owner_of(p) == owner
        and p["name"].casefold() == name.casefold()
        and p["id"] != exclude_id
        for p in playlists
    )


def list_playlists(owner=None):
    with _storage_lock:
        pls = _load()

        if owner is not None:
            owner = normalize_owner(owner)
            pls = [p for p in pls if _owner_of(p) == owner]

        return pls


def save_playlist(name, track_ids, owner):
    name = (name or "").strip()
    owner = normalize_owner(owner)

    if not owner:
        raise ValueError("ユーザー名が指定されていません")
    if not name:
        raise ValueError("プレイリスト名を入力してください")

    with _storage_lock:
        pls = _load()

        if _name_taken(pls, owner, name):
            raise ValueError("同じ名前のプレイリストがすでにあります")

        pl = {
            "id": uuid.uuid4().hex[:8],
            "name": name,
            "owner": owner,
            "track_ids": list(track_ids),
        }
        pls.append(pl)
        _save(pls)
        return pl


def update_playlist(pid, name, track_ids, owner):
    name = (name or "").strip()
    owner = normalize_owner(owner)

    if not name:
        raise ValueError("プレイリスト名を入力してください")

    with _storage_lock:
        pls = _load()

        for p in pls:
            if p["id"] == pid and _owner_of(p) == owner:
                if _name_taken(pls, owner, name, exclude_id=pid):
                    raise ValueError("同じ名前のプレイリストがすでにあります")
                p["name"] = name
                p["owner"] = owner
                p["track_ids"] = list(track_ids)
                _save(pls)
                return p

        raise ValueError("プレイリストが見つかりません")


def delete_playlist(pid, owner):
    owner = normalize_owner(owner)

    with _storage_lock:
        pls = _load()
        new = [p for p in pls if not (p["id"] == pid and _owner_of(p) == owner)]

        if len(new) == len(pls):
            return False

        _save(new)
        return True
