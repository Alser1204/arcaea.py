
import os
import threading
from flask import Flask, request, redirect, url_for, render_template_string, flash

from audio_storage import upload_audio, list_audio, delete_audio

app = Flask(__name__)
app.secret_key = os.getenv("WEB_SECRET_KEY", "change-this-secret")

MAX_FILE_SIZE = 100 * 1024 * 1024  # 100MB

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
        .message { color: #333; }
    </style>
</head>
<body>

<h1>音声管理</h1>

<div class="box">
    <h2>音声をアップロード</h2>

    <form action="/upload" method="post" enctype="multipart/form-data">
        <label>曲名</label>
        <input type="text" name="track_name" required>

        <label>音声ファイル</label>
        <input type="file" name="audio_file" accept="audio/*" required>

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
    return render_template_string(HTML, tracks=tracks)


@app.route("/upload", methods=["POST"])
def upload():
    uploaded_file = request.files.get("audio_file")
    track_name = request.form.get("track_name", "")

    if not uploaded_file or not uploaded_file.filename:
        return "ファイルが選択されていません", 400

    file_data = uploaded_file.read(MAX_FILE_SIZE + 1)

    if len(file_data) > MAX_FILE_SIZE:
        return "ファイルサイズは100MB以下にしてください", 413

    try:
        upload_audio(
            file_data=file_data,
            filename=uploaded_file.filename,
            track_name=track_name
        )
    except ValueError as e:
        return str(e), 400
    except Exception:
        app.logger.exception("音声アップロードに失敗しました")
        return "アップロードに失敗しました", 500

    return redirect(url_for("index"))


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
