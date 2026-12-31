import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

GRAPH_VERSION = os.environ.get("FB_GRAPH_VERSION", "v27.0")
PAGE_ID = (os.environ.get("FACEBOOK_PAGE_ID") or os.environ.get("FB_PAGE_ID") or "").strip()
ACCESS_TOKEN = (
    os.environ.get("FACEBOOK_ACCESS_TOKEN") or os.environ.get("FB_PAGE_ACCESS_TOKEN") or ""
).strip()

REEL_PATH = os.environ.get("REEL_PATH", "").strip()
CAPTION = os.environ.get("REEL_CAPTION", "").strip()
IS_AI_GENERATED = os.environ.get("IS_AI_GENERATED", "false").strip().lower() == "true"
POST_VIDEO_STORY = os.environ.get("POST_VIDEO_STORY", "false").strip().lower() == "true"
SCHEDULED_PUBLISH_TIME = os.environ.get("SCHEDULED_PUBLISH_TIME", "").strip()

STATE_PATH = "data/reel_publish_state.json"


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def http_post_form(url, data, timeout=60):
    encoded = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(url, data=encoded, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"ERROR HTTP {exc.code} from {url}: {body}", file=sys.stderr)
        sys.exit(1)


def http_get_json(url, timeout=30):
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_binary(upload_url, file_path, timeout=180):
    file_size = os.path.getsize(file_path)
    with open(file_path, "rb") as f:
        video_bytes = f.read()

    req = urllib.request.Request(
        upload_url,
        data=video_bytes,
        method="POST",
        headers={
            "Authorization": f"OAuth {ACCESS_TOKEN}",
            "offset": "0",
            "file_size": str(file_size),
            "Content-Type": "application/octet-stream",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"ERROR HTTP {exc.code} uploading video bytes: {body}", file=sys.stderr)
        sys.exit(1)


def poll_video_status(video_id, attempts=5, delay=6):
    url = (
        f"https://graph.facebook.com/{GRAPH_VERSION}/{video_id}"
        f"?fields=status&access_token={urllib.parse.quote(ACCESS_TOKEN)}"
    )
    for i in range(attempts):
        try:
            data = http_get_json(url)
            status = data.get("status", {})
            print(f"Status poll {i + 1}/{attempts}: {status}")
            p_phase = (status.get("processing_phase") or {}).get("status")
            pub_phase = (status.get("publishing_phase") or {}).get("status")
            if p_phase in ("complete", "error") or pub_phase in ("complete", "error"):
                return status
        except Exception as exc:
            print(f"WARN: Status poll failed: {exc}", file=sys.stderr)
            return None
        time.sleep(delay)
    return None


def publish_video_story(file_path):
    start_url = f"https://graph.facebook.com/{GRAPH_VERSION}/{PAGE_ID}/video_stories"
    start_resp = http_post_form(start_url, {"upload_phase": "start", "access_token": ACCESS_TOKEN})
    video_id = start_resp.get("video_id")
    upload_url = (
        start_resp.get("upload_url")
        or f"https://rupload.facebook.com/video-upload/{GRAPH_VERSION}/{video_id}"
    )
    if not video_id:
        raise RuntimeError(f"No video_id for video story: {start_resp}")
    upload_binary(upload_url, file_path)
    finish_data = {
        "upload_phase": "finish",
        "video_id": video_id,
        "access_token": ACCESS_TOKEN,
    }
    if IS_AI_GENERATED:
        finish_data["is_ai_generated"] = "true"
    return http_post_form(start_url, finish_data)


def main():
    if not PAGE_ID or not ACCESS_TOKEN:
        print(
            "ERROR: FACEBOOK_PAGE_ID/FACEBOOK_ACCESS_TOKEN (or FB_PAGE_ID/FB_PAGE_ACCESS_TOKEN) missing.",
            file=sys.stderr,
        )
        sys.exit(1)

    if not REEL_PATH or not os.path.exists(REEL_PATH):
        print(f"ERROR: Reel file not found at '{REEL_PATH}'.", file=sys.stderr)
        sys.exit(1)

    file_size = os.path.getsize(REEL_PATH)
    if file_size < 50000:
        print(f"ERROR: Reel file '{REEL_PATH}' is too small ({file_size} bytes).", file=sys.stderr)
        sys.exit(1)

    start_url = f"https://graph.facebook.com/{GRAPH_VERSION}/{PAGE_ID}/video_reels"
    print(f"Initializing Reel upload for '{REEL_PATH}' ({file_size} bytes)...")
    start_resp = http_post_form(start_url, {"upload_phase": "start", "access_token": ACCESS_TOKEN})

    video_id = start_resp.get("video_id")
    upload_url = (
        start_resp.get("upload_url")
        or f"https://rupload.facebook.com/video-upload/{GRAPH_VERSION}/{video_id}"
    )
    if not video_id:
        print(f"ERROR: No video_id returned from start phase: {start_resp}", file=sys.stderr)
        sys.exit(1)

    print(f"Uploading binary for video_id={video_id}...")
    upload_resp = upload_binary(upload_url, REEL_PATH)
    print(f"Upload response: {upload_resp}")

    description = CAPTION
    if IS_AI_GENERATED and "ai" not in description.lower():
        description = f"{description}\n\nAI-assisted visual reel.".strip()

    scheduled_ts = None
    if SCHEDULED_PUBLISH_TIME:
        try:
            raw_ts = int(float(SCHEDULED_PUBLISH_TIME))
        except ValueError:
            print(f"ERROR: Invalid SCHEDULED_PUBLISH_TIME='{SCHEDULED_PUBLISH_TIME}'.", file=sys.stderr)
            sys.exit(1)
        now_ts = int(time.time())
        if raw_ts > now_ts + 29 * 86400:
            print("ERROR: scheduled_publish_time exceeds Facebook's 29-day maximum.", file=sys.stderr)
            sys.exit(1)
        if raw_ts >= now_ts + 120:
            if raw_ts < now_ts + 630:
                print(f"Adjusting scheduled_publish_time from {raw_ts} to {now_ts + 660} to meet Meta 10-min minimum.")
                scheduled_ts = now_ts + 660
            else:
                scheduled_ts = raw_ts
        else:
            print(f"WARN: scheduled_publish_time {raw_ts} is too close to now ({now_ts}); publishing immediately.")

    video_state = "SCHEDULED" if scheduled_ts else "PUBLISHED"
    print(f"Sending Reel video_id={video_id} ({video_state}) to Facebook Page {PAGE_ID}...")
    finish_data = {
        "upload_phase": "finish",
        "video_id": video_id,
        "video_state": video_state,
        "description": description,
        "access_token": ACCESS_TOKEN,
    }
    if scheduled_ts:
        finish_data["scheduled_publish_time"] = str(scheduled_ts)
    if IS_AI_GENERATED:
        finish_data["is_ai_generated"] = "true"
    finish_resp = http_post_form(start_url, finish_data)
    print(f"Reel finish response: {finish_resp}")
    if finish_resp.get("success") is False:
        print(f"ERROR: Meta Reels publish failed: {finish_resp}", file=sys.stderr)
        sys.exit(1)

    final_status = poll_video_status(video_id)

    story_resp = None
    if POST_VIDEO_STORY and not scheduled_ts:
        try:
            story_resp = publish_video_story(REEL_PATH)
            print(f"Video Story published: {story_resp}")
        except Exception as exc:
            print(f"WARN: Video story cross-post failed: {exc}", file=sys.stderr)

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    state = load_json(STATE_PATH, {})
    key = os.path.splitext(os.path.basename(REEL_PATH))[0]
    state[key] = {
        "reel_video_id": video_id,
        "reel_path": REEL_PATH,
        "video_state": video_state,
        "scheduled_publish_time": scheduled_ts,
        "reel_status": final_status,
        "story_response": story_resp,
        "published_at": now_iso,
    }
    save_json(STATE_PATH, state)
    print(f"Saved reel state to {STATE_PATH}.")


if __name__ == "__main__":
    main()
