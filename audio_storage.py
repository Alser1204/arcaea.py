import os
import uuid
import json
import mimetypes
import threading

from pathlib import Path
from datetime import datetime, timedelta, timezone
from botocore.config import Config
import boto3
from botocore.exceptions import ClientError

s3 = boto3.client(
    "s3",
    endpoint_url=R2_ENDPOINT,
    aws_access_key_id=R2_ACCESS_KEY_ID,
    aws_secret_access_key=R2_SECRET_ACCESS_KEY,
    region_name="auto",
    config=Config(signature_version="s3v4"),
)

# =========================
# R2設定
# =========================

R2_ACCOUNT_ID = os.getenv("R2_ACCOUNT_ID")
R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID")
R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY")
R2_BUCKET_NAME = os.getenv("R2_BUCKET_NAME")
R2_ENDPOINT = os.getenv("R2_ENDPOINT")

MAX_AUDIO_FILES = 50  # 1ユーザーあたりの上限

# 自動削除までの時間。0以下なら自動削除しない（既定）
AUDIO_EXPIRE_HOURS = int(os.getenv("AUDIO_EXPIRE_HOURS", "0"))

# owner を持たない古いデータを、このユーザーのものとして扱う（空なら誰にも見えない）
LEGACY_OWNER = os.getenv("LEGACY_OWNER", "").strip().casefold()

METADATA_KEY = "data/metadata.json"

# 同時操作による管理情報の競合を防ぐ
_storage_lock = threading.RLock()


# =========================
# R2クライアント
# =========================

s3 = boto3.client(
    "s3",
    endpoint_url=R2_ENDPOINT,
    aws_access_key_id=R2_ACCESS_KEY_ID,
    aws_secret_access_key=R2_SECRET_ACCESS_KEY,
    region_name="auto"
)

BUCKET = R2_BUCKET_NAME


# =========================
# ユーザー名の扱い
# =========================

def normalize_owner(name):
    """ユーザー名を比較用に正規化する（前後の空白除去・大文字小文字無視）"""
    return (name or "").strip().casefold()


def _owner_of(item):
    """曲・プレイリストの持ち主。未設定なら LEGACY_OWNER"""
    return item.get("owner") or LEGACY_OWNER


# =========================
# 管理情報
# =========================

def _load_metadata():
    """R2から管理情報を読み込む"""

    try:
        response = s3.get_object(
            Bucket=BUCKET,
            Key=METADATA_KEY
        )

        data = json.loads(response["Body"].read().decode("utf-8"))

        data.setdefault("tracks", {})

        return data

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code")

        if error_code in ("NoSuchKey", "404", "NotFound"):
            return {"tracks": {}}

        raise


def _save_metadata(data):
    """管理情報をR2に保存する"""

    s3.put_object(
        Bucket=BUCKET,
        Key=METADATA_KEY,
        Body=json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ).encode("utf-8"),
        ContentType="application/json"
    )


# =========================
# 期限切れファイルの削除
# =========================

def cleanup_expired():
    """アップロードから一定時間が経過した音声を削除（AUDIO_EXPIRE_HOURS<=0 なら何もしない）"""

    if AUDIO_EXPIRE_HOURS <= 0:
        return 0

    with _storage_lock:
        data = _load_metadata()

        now = datetime.now(timezone.utc)
        expired_ids = []

        for track_id, track in data["tracks"].items():
            uploaded_at = datetime.fromisoformat(
                track["uploaded_at"]
            )

            if now - uploaded_at >= timedelta(hours=AUDIO_EXPIRE_HOURS):
                expired_ids.append(track_id)

        for track_id in expired_ids:
            track = data["tracks"].pop(track_id)

            s3.delete_object(
                Bucket=BUCKET,
                Key=track["key"]
            )

        if expired_ids:
            _save_metadata(data)

        return len(expired_ids)


# =========================
# 音声アップロード
# =========================

def upload_audio(file_data, filename, track_name, owner, source_url=None):
    """
    音声ファイルをR2にアップロードする

    file_data: bytes
    filename: 元のファイル名
    track_name: 登録する曲名
    owner: 持ち主のユーザー名
    """

    if not file_data:
        raise ValueError("ファイルが空です")

    owner = normalize_owner(owner)

    if not owner:
        raise ValueError("ユーザー名が指定されていません")

    track_name = track_name.strip()

    if not track_name:
        raise ValueError("曲名を入力してください")

    with _storage_lock:

        cleanup_expired()

        data = _load_metadata()
        tracks = data["tracks"]

        mine = [t for t in tracks.values() if _owner_of(t) == owner]

        if len(mine) >= MAX_AUDIO_FILES:
            raise ValueError(
                f"登録できる音声ファイルは1人あたり最大{MAX_AUDIO_FILES}件です"
            )

        # 曲名の重複を防止（同じユーザー内のみ）
        for track in mine:
            if track["name"].casefold() == track_name.casefold():
                raise ValueError("同じ曲名がすでに登録されています")

        track_id = uuid.uuid4().hex

        extension = Path(filename).suffix.lower()
        key = f"audio/{track_id}{extension}"

        content_type, _ = mimetypes.guess_type(filename)

        if not content_type:
            content_type = "application/octet-stream"

        # R2にアップロード
        s3.put_object(
            Bucket=BUCKET,
            Key=key,
            Body=file_data,
            ContentType=content_type
        )

        track = {
            "id": track_id,
            "name": track_name,
            "filename": filename,
            "key": key,
            "size": len(file_data),
            "owner": owner,
            "source_url": source_url,
            "uploaded_at": datetime.now(timezone.utc).isoformat()
        }

        tracks[track_id] = track

        try:
            _save_metadata(data)
        except Exception:
            # 管理情報の保存に失敗した場合はファイルも削除
            s3.delete_object(Bucket=BUCKET, Key=key)
            raise

        return track


# =========================
# 音声一覧
# =========================

def list_audio(owner=None):
    """登録済み音声の一覧を取得。owner を指定するとそのユーザーの分だけ返す"""

    with _storage_lock:
        cleanup_expired()

        data = _load_metadata()
        tracks = list(data["tracks"].values())

        if owner is not None:
            owner = normalize_owner(owner)
            tracks = [t for t in tracks if _owner_of(t) == owner]

        return sorted(tracks, key=lambda x: x["uploaded_at"])


# =========================
# 音声削除
# =========================

def delete_audio(track_id, owner=None):
    """IDを指定して音声を削除。owner を指定すると、そのユーザーの曲だけ削除できる"""

    with _storage_lock:
        cleanup_expired()

        data = _load_metadata()

        track = data["tracks"].get(track_id)

        if track is None:
            return False

        if owner is not None and _owner_of(track) != normalize_owner(owner):
            return False

        s3.delete_object(
            Bucket=BUCKET,
            Key=track["key"]
        )

        del data["tracks"][track_id]

        _save_metadata(data)

        return True


def delete_audios(track_ids, owner=None):
    """複数の音声をまとめて削除し、(削除件数, 失敗件数) を返す"""

    with _storage_lock:
        cleanup_expired()

        data = _load_metadata()
        deleted = 0
        failed = 0

        for track_id in list(track_ids):
            track = data["tracks"].get(track_id)

            if track is None:
                continue

            if owner is not None and _owner_of(track) != normalize_owner(owner):
                continue

            try:
                s3.delete_object(Bucket=BUCKET, Key=track["key"])
            except Exception:
                failed += 1
                continue

            del data["tracks"][track_id]
            deleted += 1

        if deleted:
            _save_metadata(data)

        return deleted, failed


# =========================
# 音声ダウンロード
# =========================

def download_audio(track_id, destination):
    """指定した音声を一時ファイルなどにダウンロード"""

    with _storage_lock:
        cleanup_expired()

        data = _load_metadata()

        track = data["tracks"].get(track_id)

        if track is None:
            raise ValueError("音声ファイルが見つかりません")

        s3.download_file(
            BUCKET,
            track["key"],
            str(destination)
        )

        return track

def rename_audio(track_id, new_name, owner):
    """曲名を変更する（同じユーザー内で重複不可）"""

    new_name = (new_name or "").strip()
    owner = normalize_owner(owner)

    if not new_name:
        raise ValueError("曲名を入力してください")

    with _storage_lock:
        data = _load_metadata()
        track = data["tracks"].get(track_id)

        if track is None or _owner_of(track) != owner:
            raise ValueError("曲が見つかりません")

        for t in data["tracks"].values():
            if (
                t["id"] != track_id
                and _owner_of(t) == owner
                and t["name"].casefold() == new_name.casefold()
            ):
                raise ValueError("同じ曲名がすでに登録されています")

        track["name"] = new_name
        _save_metadata(data)
        return track

def list_owners():
    """曲を登録しているユーザー名の集合"""

    with _storage_lock:
        data = _load_metadata()
        return {_owner_of(t) for t in data["tracks"].values()} - {""}

def find_by_source(owner, source_url):
    """同じURLから保存済みの曲を探す（同じユーザー内）。無ければ None"""

    owner = normalize_owner(owner)

    with _storage_lock:
        data = _load_metadata()

        for t in data["tracks"].values():
            if _owner_of(t) == owner and t.get("source_url") == source_url:
                return t

    return None


def get_audio_url(track_id, owner=None, expires=3600):
    """ブラウザで試聴するための、期限付きURLを作る。見つからない・持ち主が違えば None"""

    with _storage_lock:
        data = _load_metadata()

    track = data["tracks"].get(track_id)

    if track is None:
        return None

    if owner is not None and _owner_of(track) != normalize_owner(owner):
        return None

    return s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET, "Key": track["key"]},
        ExpiresIn=expires,
    )
