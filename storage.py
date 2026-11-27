"""投稿と画像の保存先。

環境変数 AZURE_STORAGE_CONNECTION_STRING があれば Azure（Table Storage / Blob Storage）に、
なければパソコンのフォルダ（data/）に保存する。
接続文字列はコードやリポジトリに書かず、App Service の「環境変数」に設定すること。
"""
import json
import os
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from itertools import islice

JST = timezone(timedelta(hours=9))

SUBJECTS = ["国語", "数学", "英語", "理科", "社会", "情報", "その他"]

# 画像の種類ごとの「ファイルの先頭のバイト」と Content-Type
IMAGE_TYPES = {
    "png": ("image/png", [b"\x89PNG\r\n\x1a\n"]),
    "jpg": ("image/jpeg", [b"\xff\xd8\xff"]),
    "gif": ("image/gif", [b"GIF87a", b"GIF89a"]),
    "webp": ("image/webp", [b"RIFF"]),
}


def detect_image(data: bytes):
    """中身を見て画像の種類を判定する。画像でなければ None。"""
    for ext, (ctype, heads) in IMAGE_TYPES.items():
        for head in heads:
            if data.startswith(head):
                if ext == "webp" and data[8:12] != b"WEBP":
                    continue
                return ext, ctype
    return None


def now_iso():
    return datetime.now(JST).isoformat(timespec="seconds")


def new_post_id():
    # 新しい投稿ほど小さい値にして、一覧で新しい順に並ぶようにする
    inverted = 10**13 - int(time.time() * 1000)
    return f"{inverted:013d}{uuid.uuid4().hex[:6]}"


def new_reply_id():
    return f"{int(time.time() * 1000):013d}{uuid.uuid4().hex[:6]}"


# ---------------------------------------------------------------------------
# Azure 版
# ---------------------------------------------------------------------------
class AzureStore:
    kind = "azure"

    def __init__(self, conn_str):
        from azure.core.exceptions import ResourceExistsError
        from azure.data.tables import TableServiceClient
        from azure.storage.blob import BlobServiceClient

        tables = TableServiceClient.from_connection_string(conn_str)
        self.posts = tables.create_table_if_not_exists("posts")
        self.replies = tables.create_table_if_not_exists("replies")

        blobs = BlobServiceClient.from_connection_string(conn_str)
        self.images = blobs.get_container_client("images")
        try:
            self.images.create_container()  # 非公開のまま作る（画像はアプリ経由で表示）
        except ResourceExistsError:
            pass

    @staticmethod
    def _post(e):
        return {
            "id": e["RowKey"],
            "subject": e.get("subject", ""),
            "nickname": e.get("nickname", ""),
            "title": e.get("title", ""),
            "body": e.get("body", ""),
            "image": e.get("image", ""),
            "solved": bool(e.get("solved", False)),
            "metoo": int(e.get("metoo", 0)),
            "reply_count": int(e.get("reply_count", 0)),
            "owner_token": e.get("owner_token", ""),
            "created": e.get("created", ""),
        }

    def list_posts(self, subject=None, limit=100):
        if subject:
            items = self.posts.query_entities(
                "PartitionKey eq 'post' and subject eq @s", parameters={"s": subject}
            )
        else:
            items = self.posts.query_entities("PartitionKey eq 'post'")
        return [self._post(e) for e in islice(items, limit)]

    def get_post(self, post_id):
        from azure.core.exceptions import ResourceNotFoundError

        try:
            return self._post(self.posts.get_entity("post", post_id))
        except ResourceNotFoundError:
            return None

    def add_post(self, post):
        entity = {"PartitionKey": "post", "RowKey": post["id"]}
        entity.update({k: v for k, v in post.items() if k != "id"})
        self.posts.create_entity(entity)

    def update_post(self, post_id, **fields):
        from azure.data.tables import UpdateMode

        entity = {"PartitionKey": "post", "RowKey": post_id, **fields}
        self.posts.update_entity(entity, mode=UpdateMode.MERGE)

    def list_replies(self, post_id):
        items = self.replies.query_entities(
            "PartitionKey eq @p", parameters={"p": post_id}
        )
        return [
            {
                "id": e["RowKey"],
                "nickname": e.get("nickname", ""),
                "body": e.get("body", ""),
                "created": e.get("created", ""),
            }
            for e in items
        ]

    def add_reply(self, post_id, reply):
        entity = {"PartitionKey": post_id, "RowKey": reply["id"]}
        entity.update({k: v for k, v in reply.items() if k != "id"})
        self.replies.create_entity(entity)

    def save_image(self, name, data, content_type):
        from azure.storage.blob import ContentSettings

        self.images.upload_blob(
            name, data, content_settings=ContentSettings(content_type=content_type)
        )

    def load_image(self, name):
        from azure.core.exceptions import ResourceNotFoundError

        try:
            blob = self.images.download_blob(name)
        except ResourceNotFoundError:
            return None
        ctype = blob.properties.content_settings.content_type or "application/octet-stream"
        return blob.readall(), ctype


# ---------------------------------------------------------------------------
# ローカル版（パソコンで試すとき用）
# ---------------------------------------------------------------------------
class LocalStore:
    kind = "local"

    def __init__(self, folder="data"):
        self.folder = folder
        self.image_dir = os.path.join(folder, "uploads")
        self.db_path = os.path.join(folder, "local.json")
        os.makedirs(self.image_dir, exist_ok=True)
        self.lock = threading.Lock()
        if not os.path.exists(self.db_path):
            self._save({"posts": {}, "replies": {}})

    def _load(self):
        with open(self.db_path, encoding="utf-8") as f:
            return json.load(f)

    def _save(self, db):
        with open(self.db_path, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False, indent=1)

    def list_posts(self, subject=None, limit=100):
        posts = sorted(self._load()["posts"].values(), key=lambda p: p["id"])
        if subject:
            posts = [p for p in posts if p["subject"] == subject]
        return posts[:limit]

    def get_post(self, post_id):
        return self._load()["posts"].get(post_id)

    def add_post(self, post):
        with self.lock:
            db = self._load()
            db["posts"][post["id"]] = post
            self._save(db)

    def update_post(self, post_id, **fields):
        with self.lock:
            db = self._load()
            db["posts"][post_id].update(fields)
            self._save(db)

    def list_replies(self, post_id):
        replies = self._load()["replies"].get(post_id, [])
        return sorted(replies, key=lambda r: r["id"])

    def add_reply(self, post_id, reply):
        with self.lock:
            db = self._load()
            db["replies"].setdefault(post_id, []).append(reply)
            self._save(db)

    def save_image(self, name, data, content_type):
        with open(os.path.join(self.image_dir, name), "wb") as f:
            f.write(data)

    def load_image(self, name):
        path = os.path.join(self.image_dir, os.path.basename(name))
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            data = f.read()
        found = detect_image(data)
        return data, found[1] if found else "application/octet-stream"


def get_store():
    conn = os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
    if conn:
        return AzureStore(conn)
    return LocalStore()


def new_owner_token():
    return secrets.token_urlsafe(16)
