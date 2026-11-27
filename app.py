import os
import re
import uuid
from datetime import datetime

from flask import Flask, Response, abort, redirect, render_template, request, url_for

from storage import (
    SUBJECTS,
    detect_image,
    get_store,
    new_owner_token,
    new_post_id,
    new_reply_id,
    now_iso,
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 画像は5MBまで

store = get_store()

DEFAULT_NAME = "名無しの高校生"
IMAGE_NAME = re.compile(r"^[0-9a-f]{32}\.(png|jpg|gif|webp)$")


@app.template_filter("jtime")
def jtime(value):
    try:
        return datetime.fromisoformat(value).strftime("%m/%d %H:%M")
    except (TypeError, ValueError):
        return ""


@app.context_processor
def common():
    return {"subjects": SUBJECTS, "store_kind": store.kind}


def clean(text, max_len):
    return (text or "").strip()[:max_len]


def read_image(file):
    """フォームの画像を確認して (ファイル名, データ, Content-Type) を返す。"""
    if not file or not file.filename:
        return None, None
    data = file.read()
    found = detect_image(data)
    if not found:
        return None, "画像は PNG / JPEG / GIF / WebP にしてください。"
    ext, ctype = found
    return (f"{uuid.uuid4().hex}.{ext}", data, ctype), None


# ---------------------------------------------------------------------------
# ページ
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    subject = request.args.get("subject")
    if subject not in SUBJECTS:
        subject = None
    posts = store.list_posts(subject)
    return render_template("index.html", posts=posts, current=subject)


@app.route("/new", methods=["GET", "POST"])
def new_post():
    form = {"subject": request.args.get("subject", ""), "nickname": "", "title": "", "body": ""}
    error = None

    if request.method == "POST":
        form = {
            "subject": request.form.get("subject", ""),
            "nickname": clean(request.form.get("nickname"), 20),
            "title": clean(request.form.get("title"), 50),
            "body": clean(request.form.get("body"), 1000),
        }
        image, error = read_image(request.files.get("image"))

        if not error:
            if form["subject"] not in SUBJECTS:
                error = "科目を選んでください。"
            elif not form["title"]:
                error = "タイトルを書いてください。"
            elif not form["body"]:
                error = "質問の内容を書いてください。"

        if not error:
            image_name = ""
            if image:
                image_name, data, ctype = image
                store.save_image(image_name, data, ctype)

            post_id = new_post_id()
            token = new_owner_token()
            store.add_post({
                "id": post_id,
                "subject": form["subject"],
                "nickname": form["nickname"] or DEFAULT_NAME,
                "title": form["title"],
                "body": form["body"],
                "image": image_name,
                "solved": False,
                "metoo": 0,
                "reply_count": 0,
                "owner_token": token,
                "created": now_iso(),
            })
            resp = redirect(url_for("detail", post_id=post_id))
            # 質問した本人だけが「解決！」を押せるように、ブラウザに合言葉を保存する
            resp.set_cookie(f"own_{post_id}", token, max_age=60 * 60 * 24 * 180,
                            httponly=True, samesite="Lax", secure=request.is_secure)
            return resp

    return render_template("new.html", form=form, error=error), (400 if error else 200)


@app.route("/post/<post_id>")
def detail(post_id):
    post = store.get_post(post_id)
    if not post:
        abort(404)
    replies = store.list_replies(post_id)
    is_owner = request.cookies.get(f"own_{post_id}") == post["owner_token"]
    metoo_done = post_id in request.cookies.get("metoo", "").split(",")
    return render_template("detail.html", post=post, replies=replies,
                           is_owner=is_owner, metoo_done=metoo_done,
                           error=request.args.get("error"))


@app.route("/post/<post_id>/reply", methods=["POST"])
def reply(post_id):
    post = store.get_post(post_id)
    if not post:
        abort(404)
    body = clean(request.form.get("body"), 1000)
    if not body:
        return redirect(url_for("detail", post_id=post_id, error="答えを書いてください。") + "#reply")
    store.add_reply(post_id, {
        "id": new_reply_id(),
        "nickname": clean(request.form.get("nickname"), 20) or DEFAULT_NAME,
        "body": body,
        "created": now_iso(),
    })
    store.update_post(post_id, reply_count=post["reply_count"] + 1)
    return redirect(url_for("detail", post_id=post_id) + "#replies")


@app.route("/post/<post_id>/metoo", methods=["POST"])
def metoo(post_id):
    post = store.get_post(post_id)
    if not post:
        abort(404)
    done = [x for x in request.cookies.get("metoo", "").split(",") if x]
    resp = redirect(request.referrer or url_for("detail", post_id=post_id))
    if post_id not in done:
        store.update_post(post_id, metoo=post["metoo"] + 1)
        done = (done + [post_id])[-200:]
        resp.set_cookie("metoo", ",".join(done), max_age=60 * 60 * 24 * 180,
                        samesite="Lax", secure=request.is_secure)
    return resp


@app.route("/post/<post_id>/solved", methods=["POST"])
def solved(post_id):
    post = store.get_post(post_id)
    if not post:
        abort(404)
    if request.cookies.get(f"own_{post_id}") != post["owner_token"]:
        abort(403)
    store.update_post(post_id, solved=not post["solved"])
    return redirect(url_for("detail", post_id=post_id))


@app.route("/image/<name>")
def image(name):
    """Blob Storage（ローカルでは data/uploads）から画像を読み出して表示する。"""
    if not IMAGE_NAME.match(name):
        abort(404)
    found = store.load_image(name)
    if not found:
        abort(404)
    data, ctype = found
    resp = Response(data, mimetype=ctype)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.route("/about")
def about():
    return app.send_static_file("about.html")


@app.errorhandler(404)
def not_found(e):
    return render_template("message.html", title="ページが見つかりません",
                           message="投稿が消えたか、URLがまちがっています。"), 404


@app.errorhandler(403)
def forbidden(e):
    return render_template("message.html", title="操作できません",
                           message="「解決！」にできるのは、質問した本人だけです。"), 403


@app.errorhandler(413)
def too_large(e):
    return render_template("message.html", title="画像が大きすぎます",
                           message="5MB以下の画像にしてください。"), 413


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
