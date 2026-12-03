
import os
import threading
from pathlib import Path

from flask import (
    Flask,
    request,
    redirect,
    url_for,
    render_template_string,
)

from audio_storage import upload_audio, list_audio, delete_audio

app = Flask(__name__)
app.secret_key = os.getenv("WEB_SECRET_KEY", "change-this-secret")

MAX_FILE_SIZE = 100 * 1024 * 1024  # 100MB
MAX_FILES_PER_UPLOAD = 50

HTML = """
<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>音声管理</title>
    <style>
        body {
            font-family: sans-serif;
            max-width: 700px;
            margin: 30px auto;
            padding: 0 16px;
            background: #f5f5f5;
        }
        h1 { text-align: center; }
        .box {
            background: white;
            padding: 20px;
            margin-bottom: 20px;
            border-radius: 12px;
        }
        input, button {
            box-sizing: border-box;
            width: 100%;
            padding: 12px;
            margin: 8px 0;
        }
        button {
            border: none;
            border-radius: 8px;
            background: #333;
            color: white;
            cursor: pointer;
        }
        .delete { background: #c0392b; }
        .track {
            border-bottom: 1px solid #ddd;
            padding: 12px 0;
        }
        .message {
            background: #eee;
            padding: 12px;
            border-radius: 8px;
            margin-bottom: 15px;
        }
        .hint {
            color: #666;
            font-size: 0.9em;
        }
    </style>
</head>
<body>

<h1>音声管理</h1>

<div class="box">
    <h2>音声をアップロード</h2>

    {% if message %}
    <div class="message">
        {{ message|safe }}
    </div>
    {% endif %}

    <form action="/upload" method="post" enctype="multipart/form-data">

        <label>曲名（1ファイルの場合のみ使用）</label>
        <input
            type="text"
            name="track_name"
            placeholder="空欄ならファイル名を使用"
        >

        <p class="hint">
            複数ファイルを選択した場合は、それぞれのファイル名が曲名になります。
        </p>

        <label>音声ファイル</label>
        <input
            type="file"
            name="audio_file"
            accept="audio/*"
            multiple
            required
        >

        <p class="hint">
            一度に最大50ファイル、1ファイル100MBまで
        </p>

        <button type="submit">アップロード</button>
    </form>
</div>

<div class="box">
    <h2>登録済み音声 ({{ tracks|length }}/50)</h2>

    {% for track in tracks %}
    <div class="track">
        <strong>{{ track.name }}</strong>
        <p>{{ track.filename }}</p>

        <form action="/delete/{{ track.id }}" method="post">
            <button class="delete" type="submit">削除</button>
        </form>
    </div>
    {% else %}
    <p>登録された音声はありません。</p>
    {% endfor %}
</div>

</body>
</html>
"""


@app.route("/")
def index():
    tracks = list_audio()
    message = request.args.get("message", "")
    return render_template_string(
        HTML,
        tracks=tracks,
        message=message
    )


@app.route("/upload", methods=["POST"])
def upload():
    uploaded_files = request.files.getlist("audio_file")
    track_name = request.form.get("track_name", "").strip()

    # 空のファイル入力を除外
    uploaded_files = [
        f for f in uploaded_files if f.filename
    ]

    if not uploaded_files:
        return "ファイルが選択されていません", 400

    if len(uploaded_files) > MAX_FILES_PER_UPLOAD:
        return "一度にアップロードできるのは50ファイルまでです", 400

    success_count = 0
    errors = []

    for uploaded_file in uploaded_files:
        filename = Path(uploaded_file.filename).name

        # 1ファイルなら入力された曲名を使用
        # 空欄ならファイル名（拡張子なし）を使用
        # 複数ファイルなら各ファイル名を使用
        if len(uploaded_files) == 1 and track_name:
            name = track_name
        else:
            name = Path(filename).stem

        file_data = uploaded_file.read(MAX_FILE_SIZE + 1)

        if len(file_data) > MAX_FILE_SIZE:
            errors.append(f"{filename}: 100MBを超えています")
            continue

        try:
            upload_audio(
                file_data=file_data,
                filename=filename,
                track_name=name
            )
            success_count += 1

        except ValueError as e:
            errors.append(f"{filename}: {e}")

        except Exception:
            app.logger.exception(
                "音声アップロードに失敗しました"
            )
            errors.append(f"{filename}: アップロードに失敗しました")

    message = f"{success_count}件アップロードしました。"

    if errors:
        message += "<br>失敗したファイル:<br>"
        message += "<br>".join(
            str(error).replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            for error in errors
        )

    return redirect(
        url_for("index", message=message)
    )


@app.route("/delete/<track_id>", methods=["POST"])
def delete(track_id):
    delete_audio(track_id)
    return redirect(url_for("index"))


def run_web_server():
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
        debug=False,
        use_reloader=False
    )


def start_web_server():
    thread = threading.Thread(
        target=run_web_server,
        daemon=True
    )
    thread.start()
