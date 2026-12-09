import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import timedelta
from audio_import import fetch_audio, canonical_url
from audio_storage import (
    upload_audio, list_audio, delete_audio, delete_audios, rename_audio,
    normalize_owner, find_by_source, get_audio_url,
)
from flask import (
    Flask,
    request,
    redirect,
    url_for,
    render_template_string,
    session,
)

from markupsafe import escape
from audio_normalize import normalize_audio
from playlist_storage import (
    list_playlists,
    save_playlist,
    update_playlist,
    delete_playlist,
)

app = Flask(__name__)
app.permanent_session_lifetime = timedelta(days=365)

def current_user():
    return session.get("user", "")
    
app.secret_key = os.getenv("WEB_SECRET_KEY", "change-this-secret")

MAX_FILE_SIZE = 100 * 1024 * 1024  # 100MB
MAX_FILES_PER_UPLOAD = 50
NORMALIZE_WORKERS = 3  # 同時に正規化するファイル数

HTML = """
<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>音声管理</title>
    <style>
        * { box-sizing: border-box; }
        body {
            font-family: sans-serif;
            margin: 0;
            padding: 16px;
            background: #f5f5f5;
            color: #222;
            overflow-wrap: anywhere;   /* 長い文字列は、どこでも折り返す */
        }
        .wrap { max-width: 1000px; margin: 0 auto; }
        h1 { text-align: center; font-size: 1.4em; margin: 8px 0 16px; }

        .message {
            background: #e8eef7;
            padding: 12px;
            border-radius: 8px;
            margin-bottom: 16px;
        }

        /* スマホ: 1列。minmax(0,1fr) で、中身に押し広げられないようにする */
        .layout {
            display: grid;
            grid-template-columns: minmax(0, 1fr);
            grid-template-areas:
                "upload"
                "tracks"
                "plform"
                "playlists";
            gap: 16px;
            align-items: start;
        }
        /* PC: 2列（左: 操作 / 右: 曲一覧） */
        @media (min-width: 800px) {
            .layout {
                grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
                grid-template-areas:
                    "upload tracks"
                    "plform tracks"
                    "playlists tracks";
            }
        }
        .layout > * { min-width: 0; }
        .a-upload { grid-area: upload; }
        .a-tracks { grid-area: tracks; }
        .a-plform { grid-area: plform; }
        .a-playlists { grid-area: playlists; }

        .box {
            background: white;
            padding: 14px 16px;
            border-radius: 12px;
        }
        h2 { font-size: 1.05em; margin: 0 0 8px; }

        details > summary {
            cursor: pointer;
            font-weight: bold;
            font-size: 1.05em;
        }
        details[open] > summary { margin-bottom: 10px; }

        input[type=text], input[type=file] {
            width: 100%;
            padding: 10px;
            margin: 6px 0;
            border: 1px solid #ccc;
            border-radius: 8px;
            background: white;
        }
        input[type=checkbox] { width: 18px; height: 18px; flex: none; }

        button, .btn {
            border: none;
            border-radius: 8px;
            background: #333;
            color: white;
            cursor: pointer;
            padding: 10px 14px;
            font-size: 0.95em;
            text-decoration: none;
            display: inline-block;
        }
        .btn-block { width: 100%; margin-top: 6px; text-align: center; }
        .btn-sm { padding: 6px 10px; font-size: 0.85em; }
        .btn-sub { background: #888; }
        .delete { background: #c0392b; }
        .icon-btn { padding: 6px 9px; font-size: 0.9em; line-height: 1; }

        .hint { color: #666; font-size: 0.85em; margin: 4px 0; }
        .toolbar { display: flex; gap: 6px; flex-wrap: wrap; margin: 6px 0; }
        .toolbar form { margin: 0; }

        /* 一覧: 高さを制限して、中だけスクロール */
        .scroll { max-height: 55vh; overflow-y: auto; }

        .item {
            display: flex;
            align-items: center;
            gap: 8px;
            padding: 8px 0;
            border-bottom: 1px solid #eee;
        }
        .item:last-child { border-bottom: none; }
        .item form { margin: 0; }

        .item-check {
            display: flex;
            align-items: center;
            gap: 10px;
            flex: 1;
            min-width: 0;
            cursor: pointer;
        }
        .item-main { display: block; flex: 1; min-width: 0; }

        /* 曲名: 2行まで表示して、残りは「…」。全文は title 属性で表示 */
        .item-title {
            display: -webkit-box;
            -webkit-box-orient: vertical;
            -webkit-line-clamp: 2;
            line-clamp: 2;
            overflow: hidden;
            font-weight: bold;
        }
        .item-sub {
            display: block;
            color: #666;
            font-size: 0.8em;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        .actions { display: flex; gap: 4px; flex: none; }

        /* プレイリストの曲一覧（折りたたみ） */
        .pl-detail { margin-top: 4px; }
        .pl-detail > summary {
            font-size: 0.85em;
            font-weight: normal;
            color: #555;
        }
        .pl-list {
            margin: 6px 0 0;
            padding-left: 1.6em;
            max-height: 160px;
            overflow-y: auto;
            font-size: 0.85em;
        }
        .player { margin: 6px 0; }
        .player audio { width: 100%; }
        .order-list { list-style: none; margin: 6px 0; padding: 0; max-height: 220px; overflow-y: auto; }
        .order-list li { display: flex; align-items: center; gap: 6px; padding: 3px 0; font-size: 0.9em; }
        .order-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .order-list button { padding: 2px 8px; font-size: 0.8em; }
        .empty { color: #666; margin: 4px 0; }
    </style>
</head>
<body>
<div class="wrap">

<h1>音声管理</h1>
<div style="text-align:center; margin-bottom:12px">
    ユーザー: <strong>{{ user }}</strong>
    <form action="/logout" method="post" style="display:inline">
        <button type="submit" class="btn-sub btn-sm">切り替え</button>
    </form>
</div>

{% if message %}
<div class="message">
    {{ message|safe }}
</div>
{% endif %}

<div class="layout">

    <!-- アップロード -->
    <div class="box a-upload">
        <details open>
            <summary>音声をアップロード</summary>
            <form action="/upload" method="post" enctype="multipart/form-data">
                <input
                    type="text"
                    name="track_name"
                    placeholder="曲名（1ファイルのみ。空欄ならファイル名）"
                >
                <input
                    type="file"
                    name="audio_file"
                    accept="audio/*"
                    multiple
                    required
                >
                <p class="hint">
                    最大50ファイル／1ファイル100MBまで。複数選択時はファイル名が曲名になります。
                </p>
                <button class="btn-block" type="submit">アップロード</button>
            </form>
        </details>
        <details style="margin-top:10px">
            <summary>URLから取り込み</summary>
            <form action="/import_url" method="post">
                <input type="text" name="url" placeholder="https://..." required>
                <input type="text" name="title" placeholder="曲名（空欄なら動画タイトル）">
                <button class="btn-block" type="submit">取り込み</button>
            </form>
            {% for j in jobs %}
            <p class="hint">{{ j.status }}: {{ j.detail or j.url }}</p>
            {% endfor %}
        </details>
    </div>

    <!-- 登録済み音声 -->
    <div class="box a-tracks">
        <h2>登録済み音声 ({{ tracks|length }}/50)</h2>
        <div class="player">
            <div id="now" class="hint">▶ を押すと試聴できます</div>
            <audio id="player" controls preload="none"></audio>
        </div>
        <input type="text" id="filter" placeholder="曲名で絞り込み">
        <div class="toolbar">
            <button type="button" class="btn-sub btn-sm" onclick="setAll(true)">すべて選択</button>
            <button type="button" class="btn-sub btn-sm" onclick="setAll(false)">選択解除</button>
            <button type="submit" form="plform" formaction="/delete_selected" formnovalidate
                    class="delete btn-sm"
                    onclick="return confirm('チェックした曲を削除しますか？')">選択削除</button>
            <form action="/delete_all" method="post"
                  onsubmit="return confirm('登録済みの音声をすべて削除します。よろしいですか？')">
                <button type="submit" class="delete btn-sm">全件削除</button>
            </form>
        </div>
        <div class="scroll" id="tracklist">
            {% for track in tracks %}
            <div class="item" data-id="{{ track.id }}"
                 data-name="{{ track.name|lower }}" data-title="{{ track.name }}">
                <label class="item-check">
                    <input
                        type="checkbox"
                        class="trk"
                        name="track_ids"
                        value="{{ track.id }}"
                        form="plform"
                        {% if edit_pl and track.id in edit_pl.track_ids %}checked{% endif %}
                    >
                    <span class="item-main">
                        <span class="item-title" title="{{ track.name }}">{{ track.name }}</span>
                        <span class="item-sub" title="{{ track.filename }}">{{ track.filename }}</span>
                    </span>
                </label>
                <div class="actions">
                    <button type="button" class="btn-sub icon-btn" title="試聴"
                            data-name="{{ track.name }}"
                            onclick="playPreview('{{ track.id }}', this)">▶</button>
                    <form action="/rename/{{ track.id }}" method="post"
                          data-name="{{ track.name }}" onsubmit="return askName(this)">
                        <input type="hidden" name="new_name">
                        <button class="btn-sub icon-btn" type="submit" title="名前変更">✏️</button>
                    </form>
                    <form action="/delete/{{ track.id }}" method="post"
                          onsubmit="return confirm('削除しますか？')">
                        <button class="delete icon-btn" type="submit" title="削除">🗑</button>
                    </form>
                </div>
            </div>
            {% else %}
            <p class="empty">登録された音声はありません。</p>
            {% endfor %}
        </div>
    </div>

    <!-- プレイリスト作成・編集 -->
    <div class="box a-plform">
        <details open>
            <summary>{{ "プレイリストを編集" if edit_pl else "プレイリストを作成" }}</summary>
            <form id="plform" action="/playlist/save" method="post">
                <input type="hidden" name="pid" value="{{ edit_pl.id if edit_pl else '' }}">
                <input type="hidden" name="order" id="orderField">
                <input
                    type="text"
                    name="playlist_name"
                    value="{{ edit_pl.name if edit_pl else '' }}"
                    placeholder="プレイリスト名"
                    required
                >
                <p class="hint">
                    「登録済み音声」でチェックした曲が、下の再生順に入ります。▲▼で並べ替えられます。
                </p>
                <ol id="orderList" class="order-list"></ol>
                <button class="btn-block" type="submit">
                    {{ "更新" if edit_pl else "作成" }}（<span id="selcount">0</span>曲）
                </button>
                {% if edit_pl %}
                <a class="btn btn-sub btn-block" href="/">編集をやめる</a>
                {% endif %}
            </form>
        </details>
    </div>

    <!-- プレイリスト一覧 -->
    <div class="box a-playlists">
        <h2>プレイリスト ({{ playlists|length }})</h2>
        <div class="scroll">
            {% for p in playlists %}
            <div class="item">
                <div class="item-main">
                    <span class="item-title" title="{{ p.name }}">{{ p.name }}</span>
                    <span class="item-sub">
                        {{ p.track_names|length }}曲{% if p.missing %} ・削除済みの曲 {{ p.missing }}件{% endif %}
                    </span>
                    {% if p.track_names %}
                    <details class="pl-detail">
                        <summary>曲を表示</summary>
                        <ol class="pl-list">
                            {% for n in p.track_names %}<li>{{ n }}</li>{% endfor %}
                        </ol>
                    </details>
                    {% endif %}
                </div>
                <div class="actions">
                    <a class="btn btn-sub icon-btn" href="/?edit={{ p.id }}" title="編集">✏️</a>
                    <form action="/playlist/delete/{{ p.id }}" method="post"
                          onsubmit="return confirm('削除しますか？')">
                        <button class="delete icon-btn" type="submit" title="削除">🗑</button>
                    </form>
                </div>
            </div>
            {% else %}
            <p class="empty">プレイリストはありません。</p>
            {% endfor %}
        </div>
    </div>

</div>
</div>

<script>
    // ---- 曲名での絞り込み ----
    const filterInput = document.getElementById("filter");
    filterInput.addEventListener("input", () => {
        const v = filterInput.value.trim().toLowerCase();
        document.querySelectorAll("#tracklist .item").forEach(el => {
            el.style.display = el.dataset.name.includes(v) ? "" : "none";
        });
    });

    // ---- 曲名の変更 ----
    function askName(form) {
        const n = prompt("新しい曲名", form.dataset.name);
        if (n === null) return false;
        form.new_name.value = n;
        return true;
    }

    // ---- 試聴 ----
    function playPreview(id, btn) {
        const p = document.getElementById("player");
        p.src = "/preview/" + id;
        document.getElementById("now").textContent = "試聴中: " + btn.dataset.name;
        p.play();
    }

    // ---- プレイリストの再生順 ----
    const titles = {};
    document.querySelectorAll("#tracklist .item").forEach(el => {
        titles[el.dataset.id] = el.dataset.title;
    });

    let order = {{ edit_order|tojson }};

    function makeButton(label, onClick) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "btn-sub";
        b.textContent = label;
        b.addEventListener("click", onClick);
        return b;
    }

    function move(i, d) {
        const j = i + d;
        if (j < 0 || j >= order.length) return;
        [order[i], order[j]] = [order[j], order[i]];
        renderOrder();
    }

    function renderOrder() {
        const ol = document.getElementById("orderList");
        ol.innerHTML = "";

        order.forEach((id, i) => {
            const li = document.createElement("li");
            const name = document.createElement("span");
            name.className = "order-name";
            name.textContent = (i + 1) + ". " + (titles[id] || id);
            li.appendChild(name);
            li.appendChild(makeButton("▲", () => move(i, -1)));
            li.appendChild(makeButton("▼", () => move(i, 1)));
            ol.appendChild(li);
        });

        document.getElementById("orderField").value = order.join(",");
        document.getElementById("selcount").textContent = order.length;
    }

    // チェックの状態を、再生順リストに反映する
    // （外した曲は削除、新しくチェックした曲は末尾に追加）
    function syncFromChecks() {
        const checked = [...document.querySelectorAll(".trk:checked")].map(c => c.value);
        order = order.filter(id => checked.includes(id));
        checked.forEach(id => { if (!order.includes(id)) order.push(id); });
        renderOrder();
    }

    // 表示中の曲を一括で選択/解除（絞り込みで隠れている曲は対象外）
    function setAll(v) {
        document.querySelectorAll("#tracklist .item").forEach(el => {
            if (el.style.display !== "none") {
                el.querySelector(".trk").checked = v;
            }
        });
        syncFromChecks();
    }

    document.querySelectorAll(".trk").forEach(c => c.addEventListener("change", syncFromChecks));
    renderOrder();
</script>

</body>
</html>
"""

LOGIN_HTML = """
<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>音声管理</title>
    <style>
        body { font-family: sans-serif; max-width: 420px; margin: 60px auto;
               padding: 0 16px; background: #f5f5f5; }
        .box { background: #fff; padding: 20px; border-radius: 12px; }
        input, button { box-sizing: border-box; width: 100%; padding: 12px; margin: 8px 0; }
        button { border: none; border-radius: 8px; background: #333;
                 color: #fff; cursor: pointer; }
        .hint { color: #666; font-size: 0.85em; }
        .message { background: #e8eef7; padding: 12px; border-radius: 8px;
                   margin-bottom: 12px; }
    </style>
</head>
<body>
<div class="box">
    <h2>音声管理</h2>
    {% if message %}<div class="message">{{ message|safe }}</div>{% endif %}
    <form action="/login" method="post">
        <input type="text" name="username" placeholder="Discordのユーザー名" required autofocus>
        <p class="hint">
            Discordのプロフィールにある「ユーザー名」（@の後ろ）を入力してください。
            Discordで !mplay を使うときも、このユーザー名の曲が対象になります。
        </p>
        <button type="submit">開く</button>
    </form>
</div>
</body>
</html>
"""

@app.route("/")
def index():
    user = current_user()
    message = request.args.get("message", "")

    if not user:
        return render_template_string(LOGIN_HTML, message=message)

    tracks = list_audio(user)
    by_id = {t["id"]: t for t in tracks}

    playlists = []
    for p in list_playlists(user):
        names = [by_id[i]["name"] for i in p["track_ids"] if i in by_id]
        playlists.append({
            **p,
            "track_names": names,
            "missing": len(p["track_ids"]) - len(names),
        })

    edit_id = request.args.get("edit")
    edit_pl = next((p for p in playlists if p["id"] == edit_id), None)
    edit_order = [i for i in edit_pl["track_ids"] if i in by_id] if edit_pl else []

    return render_template_string(
        HTML,
        user=user,
        tracks=tracks,
        playlists=playlists,
        edit_pl=edit_pl,
        edit_order=edit_order,
        jobs=import_jobs.get(user, []),
        message=message
    )

@app.route("/preview/<track_id>")
def preview(track_id):
    user = current_user()
    if not user:
        return "", 403

    url = get_audio_url(track_id, owner=user)
    if url is None:
        return "", 404

    return redirect(url)

@app.route("/login", methods=["POST"])
def login():
    user = normalize_owner(request.form.get("username", ""))

    if not user:
        return redirect(url_for("index", message="ユーザー名を入力してください。"))

    session.permanent = True
    session["user"] = user
    return redirect(url_for("index"))


@app.route("/logout", methods=["POST"])
def logout():
    session.pop("user", None)
    return redirect(url_for("index"))

NORMALIZE_ENABLED = False  # True にすると、アップロード時に音量を揃える


def _normalize_safe(file_data, filename):
    """音量を正規化する。失敗したら元の音声をそのまま返す"""
    if not NORMALIZE_ENABLED:
        return file_data, filename

    try:
        return normalize_audio(file_data, filename)
    except Exception:
        app.logger.exception("音量の正規化に失敗したため、元の音声を登録します")
        return file_data, filename


@app.route("/upload", methods=["POST"])
def upload():
    user = current_user()
    if not user:
        return redirect(url_for("index"))
    uploaded_files = [
        f for f in request.files.getlist("audio_file") if f.filename
    ]
    track_name = request.form.get("track_name", "").strip()

    if not uploaded_files:
        return "ファイルが選択されていません", 400

    if len(uploaded_files) > MAX_FILES_PER_UPLOAD:
        return "一度にアップロードできるのは50ファイルまでです", 400

    success_count = 0
    errors = []

    # メモリを使いすぎないよう、NORMALIZE_WORKERS件ずつ処理する
    for i in range(0, len(uploaded_files), NORMALIZE_WORKERS):
        chunk = uploaded_files[i:i + NORMALIZE_WORKERS]
        items = []  # (元のファイル名, 曲名, データ)

        for uploaded_file in chunk:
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

            items.append((filename, name, file_data))

        # 並列で正規化
        with ThreadPoolExecutor(max_workers=NORMALIZE_WORKERS) as ex:
            results = list(ex.map(
                lambda it: _normalize_safe(it[2], it[0]), items
            ))

        # 登録は1件ずつ（管理情報の競合を避ける）
        for (orig_name, name, _), (data, new_filename) in zip(items, results):
            try:
                upload_audio(
                    file_data=data,
                    filename=new_filename,
                    track_name=name,
                    owner=user,
                )
                success_count += 1

            except ValueError as e:
                errors.append(f"{orig_name}: {e}")

            except Exception:
                app.logger.exception("音声アップロードに失敗しました")
                errors.append(f"{orig_name}: アップロードに失敗しました")

    message = f"{success_count}件アップロードしました。"

    if errors:
        message += "<br>失敗したファイル:<br>"
        message += "<br>".join(
            str(error).replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            for error in errors
        )

    return redirect(url_for("index", message=message))


@app.route("/delete/<track_id>", methods=["POST"])
def delete(track_id):
    user = current_user()
    if user:
        delete_audio(track_id, owner=user)
    return redirect(url_for("index"))


@app.route("/delete_selected", methods=["POST"])
def delete_selected():
    user = current_user()
    if not user:
        return redirect(url_for("index"))

    ids = request.form.getlist("track_ids")

    if not ids:
        return redirect(url_for("index", message="削除する曲が選択されていません。"))

    deleted, failed = delete_audios(ids, owner=user)
    message = f"{deleted}件削除しました。"

    if failed:
        message += f"（{failed}件は削除に失敗しました）"

    return redirect(url_for("index", message=message))


@app.route("/delete_all", methods=["POST"])
def delete_all():
    user = current_user()
    if not user:
        return redirect(url_for("index"))

    ids = [t["id"] for t in list_audio(user)]
    deleted, failed = delete_audios(ids, owner=user)
    message = f"{deleted}件すべて削除しました。"

    if failed:
        message = f"{deleted}件削除しました（{failed}件は失敗）。"

    return redirect(url_for("index", message=message))


@app.route("/playlist/save", methods=["POST"])
def playlist_save():
    user = current_user()
    if not user:
        return redirect(url_for("index"))

    pid = request.form.get("pid", "").strip()
    name = request.form.get("playlist_name", "")
    order = request.form.get("order", "").strip()
    raw_ids = [i for i in order.split(",") if i] if order else request.form.getlist("track_ids")
    valid = {t["id"] for t in list_audio(user)}
    track_ids = [i for i in dict.fromkeys(raw_ids) if i in valid]

    try:
        if pid:
            update_playlist(pid, name, track_ids, user)
            message = "プレイリストを更新しました。"
        else:
            save_playlist(name, track_ids, user)
            message = "プレイリストを作成しました。"

    except ValueError as e:
        message = str(escape(str(e)))

    except Exception:
        app.logger.exception("プレイリストの保存に失敗しました")
        message = "プレイリストの保存に失敗しました。"

    return redirect(url_for("index", message=message))


@app.route("/playlist/delete/<pid>", methods=["POST"])
def playlist_delete(pid):
    user = current_user()
    if user:
        delete_playlist(pid, user)
    return redirect(url_for("index"))

@app.route("/rename/<track_id>", methods=["POST"])
def rename(track_id):
    user = current_user()
    if not user:
        return redirect(url_for("index"))

    try:
        rename_audio(track_id, request.form.get("new_name", ""), user)
        message = "曲名を変更しました。"
    except ValueError as e:
        message = str(escape(str(e)))

    return redirect(url_for("index", message=message))

import_jobs = {}                      # ユーザー名 -> 直近の取り込み状況（メモリ上）
_import_sem = threading.Semaphore(1)  # 同時に1件だけ


def _run_import(user, url, title):
    job = {"url": url, "status": "待機中", "detail": ""}
    jobs = import_jobs.setdefault(user, [])
    jobs.append(job)
    del jobs[:-5]

    with _import_sem:
        job["status"] = "処理中"
        try:
            key = canonical_url(url)
            saved = find_by_source(user, key)

            if saved:
                job.update(status="完了", detail=f"すでに保存済み: {saved['name']}")
                return

            data, filename, auto_title = fetch_audio(url)
            data, filename = _normalize_safe(data, filename)
            track = upload_audio(
                data, filename, (title or auto_title)[:100],
                owner=user, source_url=key,
            )
            job.update(status="完了", detail=track["name"])
        except ValueError as e:
            job.update(status="失敗", detail=str(e))
        except Exception:
            app.logger.exception("URLからの取り込みに失敗しました")
            job.update(status="失敗", detail="取り込みに失敗しました")


@app.route("/import_url", methods=["POST"])
def import_url():
    user = current_user()
    if not user:
        return redirect(url_for("index"))

    url = request.form.get("url", "").strip()
    title = request.form.get("title", "").strip()

    if not url:
        return redirect(url_for("index", message="URLを入力してください。"))

    threading.Thread(
        target=_run_import, args=(user, url, title), daemon=True
    ).start()

    return redirect(url_for(
        "index",
        message="取り込みを開始しました。完了すると一覧に追加されます（ページを更新して確認）。"
    ))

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
