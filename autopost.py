#!/usr/bin/env python3
"""
autopost.py - Auto-post sa Facebook Page (ug Instagram, kung gi-setup) gikan sa posts.json

- Usa ka post kada run (kada adlaw gikan sa scheduler).
- Mo-post sa sunod nga post nga wala pa ma-post.
- Human ma-post, gi-save sa posts.json nga "posted" na.

Env vars:
  PAGE_ID, PAGE_ACCESS_TOKEN   (kinahanglan)
  IG_USER_ID                   (optional, para sa Instagram)
  IMAGE_BASE_URL               (optional, para sa "image": "pangalan.jpg")
  GRAPH_API_VERSION            (optional, default v25.0)
  DRY_RUN=1                    (test lang, walay tinuod nga post)
  RECYCLE=1                    (kung naubos na, balikon gikan sa sinugdan)
"""
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

API_VERSION = os.getenv("GRAPH_API_VERSION", "v25.0")
BASE = f"https://graph.facebook.com/{API_VERSION}"
QUEUE_FILE = Path(os.getenv("QUEUE_FILE", "posts.json"))

PAGE_ID = os.getenv("PAGE_ID", "").strip()
PAGE_TOKEN = os.getenv("PAGE_ACCESS_TOKEN", "").strip()
IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IMAGE_BASE_URL = os.getenv("IMAGE_BASE_URL", "").strip().rstrip("/")
DRY_RUN = os.getenv("DRY_RUN", "0") == "1"
RECYCLE = os.getenv("RECYCLE", "0") == "1"

POSTED_KEYS = ("posted_at", "facebook_post_id", "instagram_posted_at", "instagram_media_id")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_queue() -> list:
    with QUEUE_FILE.open(encoding="utf-8") as f:
        return json.load(f)


def save_queue(posts: list) -> None:
    with QUEUE_FILE.open("w", encoding="utf-8") as f:
        json.dump(posts, f, ensure_ascii=False, indent=2)
        f.write("\n")


def next_pending(posts: list):
    for p in posts:
        if not p.get("posted_at") and (p.get("caption") or "").strip():
            return p
    return None


def resolve_image(post: dict) -> str:
    img = (post.get("image") or "").strip()
    if not img:
        return ""
    if img.startswith(("http://", "https://")):
        return img
    if not IMAGE_BASE_URL:
        raise RuntimeError("May 'image' sa post pero walay IMAGE_BASE_URL.")
    return f"{IMAGE_BASE_URL}/{img}"


# ---------- Graph API helpers ----------

def _check(r) -> dict:
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:300]}
    if r.status_code >= 400 or "error" in body:
        raise RuntimeError(f"HTTP {r.status_code}: {body.get('error', body)}")
    return body


def graph_post(path: str, data: dict) -> dict:
    import requests
    payload = dict(data)
    payload["access_token"] = PAGE_TOKEN
    return _check(requests.post(f"{BASE}/{path}", data=payload, timeout=60))


def graph_get(path: str, params: dict) -> dict:
    import requests
    q = dict(params)
    q["access_token"] = PAGE_TOKEN
    return _check(requests.get(f"{BASE}/{path}", params=q, timeout=60))


# ---------- Facebook ----------

def post_facebook(post: dict) -> str:
    caption = post["caption"].strip()
    image = resolve_image(post)
    if image:
        res = graph_post(f"{PAGE_ID}/photos", {"url": image, "caption": caption})
        return res.get("post_id") or res.get("id", "")
    data = {"message": caption}
    if post.get("link"):
        data["link"] = post["link"]
    res = graph_post(f"{PAGE_ID}/feed", data)
    return res.get("id", "")


# ---------- Instagram (kinahanglan og litrato) ----------

def post_instagram(post: dict) -> str:
    image = resolve_image(post)
    container = graph_post(
        f"{IG_USER_ID}/media",
        {"image_url": image, "caption": post["caption"].strip()},
    )["id"]

    for _ in range(12):  # hangtod ~60 segundos
        status = graph_get(container, {"fields": "status_code"}).get("status_code")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram container status: {status}")
        time.sleep(5)

    res = graph_post(f"{IG_USER_ID}/media_publish", {"creation_id": container})
    return res.get("id", "")


# ---------- Main ----------

def main() -> int:
    posts = load_queue()
    post = next_pending(posts)

    if post is None:
        if RECYCLE and posts:
            for p in posts:
                for k in POSTED_KEYS:
                    p.pop(k, None)
            save_queue(posts)
            post = next_pending(posts)
            print("Naubos na ang queue, gi-recycle gikan sa sinugdan.")
        else:
            print("Wala nay pending nga post. Dugangi ang posts.json.")
            return 0

    if DRY_RUN:
        print("[DRY RUN] Ang sunod nga ipost:")
        print(f"id: {post.get('id')}")
        print(f"image: {post.get('image') or '(walay litrato)'}")
        print("-" * 40)
        print(post["caption"].strip())
        return 0

    if not PAGE_ID or not PAGE_TOKEN:
        print("ERROR: Kulang ang PAGE_ID o PAGE_ACCESS_TOKEN.")
        return 1

    try:
        fb_id = post_facebook(post)
    except Exception as e:  # noqa: BLE001
        print(f"ERROR sa Facebook: {e}")
        return 1

    post["posted_at"] = now_iso()
    post["facebook_post_id"] = fb_id
    save_queue(posts)
    print(f"OK Facebook: {fb_id}")

    if IG_USER_ID and (post.get("image") or "").strip():
        try:
            ig_id = post_instagram(post)
            post["instagram_posted_at"] = now_iso()
            post["instagram_media_id"] = ig_id
            save_queue(posts)
            print(f"OK Instagram: {ig_id}")
        except Exception as e:  # noqa: BLE001
            # dili fatal: nag-post na sa Facebook
            print(f"WARNING sa Instagram (wala ma-post): {e}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
