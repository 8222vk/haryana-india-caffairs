import argparse
import datetime
import hashlib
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
CONTENT_KEY_ENV = os.environ.get("REEL_CONTENT_KEY", "").strip()
REEL_LANG = (os.environ.get("REEL_LANG", "en") or "en").strip().lower()
ALLOW_REPEAT_REELS = os.environ.get("ALLOW_REPEAT_REELS", "false").strip().lower() == "true"
IS_AI_GENERATED = os.environ.get("IS_AI_GENERATED", "false").strip().lower() == "true"
POST_VIDEO_STORY = os.environ.get("POST_VIDEO_STORY", "false").strip().lower() == "true"
SCHEDULED_PUBLISH_TIME = os.environ.get("SCHEDULED_PUBLISH_TIME", "").strip()

PIB_PATH = "pib.json"
CA_PATH = "c_affairs.json"
STATE_PATH = "data/reel_publish_state.json"
MANIFEST_PATH = "data/reel_selected_item.json"
DETAILED_CA_KEYS = ("long_form", "long_form_items", "detailed_items")


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def compute_content_key(source: str, date: str, title: str) -> str:
    raw = f"{source}|{date.strip()}|{title.strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def is_placeholder_title(title: str) -> bool:
    lowered = title.strip().lower()
    return (
        not lowered
        or lowered.startswith("no pib events published")
        or lowered.startswith("no events published")
    )


def collect_detailed_items(lang: str = "en"):
    items = []

    # 1. pib.json -> detailed items array (skips placeholder entries)
    pib = load_json(PIB_PATH, {})
    for entry in pib.get("items", []):
        if not isinstance(entry, dict):
            continue
        raw_title = (entry.get("title") or "").strip()
        title = (entry.get("title_hi" if lang == "hi" else "title") or raw_title).strip()
        details = (
            entry.get("details_hi" if lang == "hi" else "details")
            or entry.get("details")
            or ""
        ).strip()
        if is_placeholder_title(title) or not details:
            continue
        date = (entry.get("date") or "").strip()
        items.append({
            "source": "pib",
            "date": date,
            "region": (entry.get("region") or "India").strip(),
            "category": (entry.get("category") or "").strip(),
            "title": title,
            "details": details,
            "official_source_url": (entry.get("official_source_url") or "").strip(),
            "content_key": compute_content_key("pib", date, raw_title or title),
        })

    # 2. c_affairs.json -> ONLY detailed/long-form arrays (explicitly skips short_notes)
    ca = load_json(CA_PATH, {})
    for key in DETAILED_CA_KEYS:
        raw_list = ca.get(key)
        if not isinstance(raw_list, list):
            continue
        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            raw_title = (entry.get("title") or entry.get("headline") or "").strip()
            title = (
                entry.get("title_hi" if lang == "hi" else "title")
                or raw_title
            ).strip()
            details = (
                entry.get("details_hi" if lang == "hi" else "details")
                or entry.get("details")
                or entry.get("body")
                or ""
            ).strip()
            if is_placeholder_title(title) or not details:
                continue
            date = (entry.get("date") or "").strip()
            items.append({
                "source": "c_affairs",
                "date": date,
                "region": (entry.get("region") or "India").strip(),
                "category": (entry.get("category") or "").strip(),
                "title": title,
                "details": details,
                "official_source_url": (entry.get("official_source_url") or "").strip(),
                "content_key": compute_content_key("c_affairs", date, raw_title or title),
            })

    return items


def build_caption(item: dict, max_len: int = 2000) -> str:
    header = f"{item['title']} ({item['date']})" if item.get("date") else item["title"]
    lines = [header]
    if item.get("category"):
        lines.append(f"Category: {item['category']} | {item.get('region', 'India')}")
    lines.append("")
    lines.append(item["details"].strip())
    if item.get("official_source_url"):
        lines.append("")
        lines.append(f"Source: {item['official_source_url']}")

    caption = "\n".join(lines).strip()
    if len(caption) > max_len:
        caption = caption[: max_len - 3].rsplit("\n", 1)[0].strip() + "..."
    return caption


def get_published_keys(state: dict) -> set:
    published = set()
    if not isinstance(state, dict):
        return published
    for value in state.values():
        if isinstance(value, dict) and value.get("content_key"):
            published.add(value["content_key"])
    return published


def resolve_reel_content(state: dict, lang: str, allow_repeat: bool):
    # Priority 1: pre-selected manifest written by select_detailed_reel_item.py
    manifest = load_json(MANIFEST_PATH, {})
    if isinstance(manifest, dict) and manifest.get("details") and manifest.get("title"):
        key = CONTENT_KEY_ENV or manifest.get("content_key") or compute_content_key(
            manifest.get("source", "detailed"),
            manifest.get("date", ""),
            manifest["title"],
        )
        caption = CAPTION or manifest.get("caption") or build_caption(manifest)
        return {
            "content_key": key,
            "source": manifest.get("source", "manifest"),
            "date": manifest.get("date", ""),
            "title": manifest["title"],
            "caption": caption,
        }

    # Priority 2: next unpublished detailed item from pib.json / c_affairs.json
    candidates = collect_detailed_items(lang=lang)
    published_keys = get_published_keys(state)

    selected = None
    for item in candidates:
        if allow_repeat or item["content_key"] not in published_keys:
            selected = item
            break

    if selected is not None:
        return {
            "content_key": CONTENT_KEY_ENV or selected["content_key"],
            "source": selected["source"],
            "date": selected["date"],
            "title": selected["title"],
            "caption": CAPTION or build_caption(selected),
        }

    # Priority 3: explicit env caption fallback if all items were already published
    if CAPTION:
        key = CONTENT_KEY_ENV or hashlib.sha256(CAPTION.encode("utf-8")).hexdigest()[:16]
        return {
            "content_key": key,
            "source": "env_caption",
            "date": "",
            "title": CAPTION.splitlines()[0][:120],
            "caption": CAPTION,
        }

    print(
        "ERROR: No unpublished detailed current affairs items found in pib.json or detailed c_affairs.json arrays.",
        file=sys.stderr,
    )
    sys.exit(1)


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
    parser = argparse.ArgumentParser(description="Publish Facebook Reel using detailed current affairs data.")
    parser.add_argument("--lang", choices=("en", "hi"), default=REEL_LANG if REEL_LANG in ("en", "hi") else "en")
    parser.add_argument("--allow-repeat", action="store_true", default=ALLOW_REPEAT_REELS)
    args = parser.parse_args()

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

    state = load_json(STATE_PATH, {})
    content = resolve_reel_content(state, lang=args.lang, allow_repeat=args.allow_repeat)
    print(
        f"Selected detailed item [{content['source']}] {content['date']}: "
        f"{content['title']} (key={content['content_key']})"
    )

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

    description = content["caption"]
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
        wait_sec = raw_ts - now_ts
        if wait_sec >= 630:
            scheduled_ts = raw_ts
        elif wait_sec > 0:
            print(f"Slot is {wait_sec}s away (today) — waiting to publish at exact time...")
            time.sleep(wait_sec)
        else:
            print(f"Slot {raw_ts} is due now (now={now_ts}) — publishing immediately.")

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
    key = os.path.splitext(os.path.basename(REEL_PATH))[0]
    state[key] = {
        "content_key": content["content_key"],
        "content_source": content["source"],
        "content_date": content["date"],
        "content_title": content["title"],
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
