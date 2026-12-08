import json
import os
import sys
import datetime
import requests

GRAPH = "https://graph.facebook.com/v25.0"
PAGE_ID = os.environ["PAGE_ID"]
TOKEN = os.environ["PAGE_ACCESS_TOKEN"]
DRY_RUN = os.environ.get("DRY_RUN") == "1"


def load():
    with open("reels.json", encoding="utf-8") as f:
        return json.load(f)


def save(items):
    with open("reels.json", "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def main():
    items = load()
    item = next((i for i in items if not i.get("posted_at")), None)
    if not item and items:
        item = min(items, key=lambda i: i["posted_at"])
        print("Loop: reposting the oldest reel.")
    if not item:
        print("No reels in the queue.")
        return

    path = os.path.join("videos", item["video"])
    if not os.path.exists(path):
        sys.exit("Video not found: " + path)
    size = os.path.getsize(path)
    print("Next reel: id", item["id"], item["video"], size, "bytes")

    if DRY_RUN:
        print("DRY RUN: nothing was posted.")
        return

    # Step 1: start the upload session
    r = requests.post(
        GRAPH + "/" + PAGE_ID + "/video_reels",
        data={"upload_phase": "start", "access_token": TOKEN},
        timeout=60,
    )
    if r.status_code != 200:
        sys.exit("Start failed: " + r.text)
    start = r.json()
    video_id = start["video_id"]
    upload_url = start["upload_url"]

    # Step 2: upload the video file
    with open(path, "rb") as f:
        up = requests.post(
            upload_url,
            headers={
                "Authorization": "OAuth " + TOKEN,
                "offset": "0",
                "file_size": str(size),
            },
            data=f,
            timeout=900,
        )
    if up.status_code != 200:
        sys.exit("Upload failed: " + up.text)

    # Step 3: publish the reel
    fin = requests.post(
        GRAPH + "/" + PAGE_ID + "/video_reels",
        data={
            "access_token": TOKEN,
            "video_id": video_id,
            "upload_phase": "finish",
            "video_state": "PUBLISHED",
            "description": item["caption"],
        },
        timeout=120,
    )
    if fin.status_code != 200:
        sys.exit("Publish failed: " + fin.text)

    print("Reel published:", fin.text)
    item["posted_at"] = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
    item["video_id"] = video_id
    save(items)


main()
