import hashlib
import json
import os
import re
import signal
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

from render_card import render_post_tiles

GRAPH_VERSION = "v27.0"
STATE_FILE = Path(".github/fb_posted_ids.json")
MAX_FB_CHARS = 6000
MAX_POSTS_PER_RUN = int(os.environ.get("MAX_POSTS_PER_RUN", "3"))  # 0 = publish all new posts in window
POST_DELAY_SECONDS = float(os.environ.get("POST_DELAY_SECONDS", "20"))
USE_IMAGE_TILES = os.environ.get("USE_IMAGE_TILES", "true").strip().lower() in {"1", "true", "yes"}
USE_FEED_ATTACHED_MEDIA = os.environ.get("USE_FEED_ATTACHED_MEDIA", "true").strip().lower() in {
    "1",
    "true",
    "yes",
}
MAX_AGE_HOURS = float(
    os.environ.get(
        "MAX_AGE_HOURS",
        str(float(os.environ.get("MAX_AGE_DAYS", "1.5")) * 24),
    )
)
SIMILARITY_THRESHOLD = float(os.environ.get("SIMILARITY_THRESHOLD", "0.72"))

IST = timezone(timedelta(hours=5, minutes=30))
THROTTLE_CODES = {4, 17, 32, 341, 368, 613, 80001}

SOURCES = [
    ("c_affairs.json", "India GK"),
    ("pib.json", "National"),
]

DISCLAIMER = (
    "Disclaimer: Independent educational/utility post by Up to Date "
    "(com.vikram.uptodate), not a government source. Verify official details "
    "on .gov.in / .nic.in portals."
)

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "in", "on", "to", "for", "with",
    "by", "from", "at", "is", "are", "was", "were", "has", "have", "had",
    "under", "over", "into", "as", "its", "india", "indian", "state",
    "government", "ministry", "scheme", "programme", "program", "new",
    "update", "highlights", "key", "launched", "approved", "announced",
}

_STOP_REQUESTED = False


def _handle_stop(signum: int, frame: object) -> None:
    global _STOP_REQUESTED
    _STOP_REQUESTED = True
    print(f"Received signal {signum}; finishing checkpoint before exit.", file=sys.stderr)


def clean_text(val: object) -> str:
    return val.strip() if isinstance(val, str) else ""


def clean_list(val: object) -> list[str]:
    if not isinstance(val, list):
        return []
    return [x.strip() for x in val if isinstance(x, str) and x.strip()]


def parse_item_date(date_str: str) -> datetime | None:
    if not date_str:
        return None
    cleaned = date_str.strip()
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def is_within_window(date_str: str, max_age_hours: float) -> bool:
    if max_age_hours <= 0:
        return True
    dt = parse_item_date(date_str)
    if dt is None:
        return False
    now_ist = datetime.now(IST)
    cutoff = now_ist - timedelta(hours=max_age_hours)
    upper_bound = now_ist + timedelta(hours=12)
    return cutoff <= dt <= upper_bound


def map_region_label(raw_region: str, source_filename: str, default_label: str) -> str:
    if source_filename == "pib.json":
        return "National"
    region = raw_region.strip().lower()
    if region == "haryana":
        return "Haryana GK"
    if region == "india":
        return "India GK"
    return raw_region.strip() or default_label


def strip_pib_urls(text: str) -> str:
    lines = []
    for line in text.splitlines():
        if "pib.gov.in" in line.lower():
            parts = [p.strip() for p in line.split(",") if "pib.gov.in" not in p.lower()]
            cleaned = ", ".join(parts)
            if not cleaned or cleaned.endswith(":"):
                continue
            lines.append(cleaned)
        else:
            lines.append(line)
    return "\n".join(lines).strip()


def trim_to_limit(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3].rsplit(" ", 1)[0] + "..."


def normalize_for_hash(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s\u0900-\u097F]", " ", text.lower())).strip()


def normalize_tokens(text: str) -> set[str]:
    cleaned = re.sub(r"[^\w\s\u0900-\u097F]", " ", text.lower())
    return {t for t in cleaned.split() if len(t) > 2 and t not in STOPWORDS}


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def make_entry_id(source_filename: str, kind: str, date_str: str, en_key: str, hi_key: str) -> str:
    raw = f"{source_filename}|{kind}|{date_str}|{en_key}|{hi_key}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"{source_filename}:{kind}:{digest}"


def make_content_hash(kind: str, en_key: str, hi_key: str) -> str:
    raw = f"{kind}|{normalize_for_hash(en_key)}|{normalize_for_hash(hi_key)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def build_header(region_label: str, category: str, kind_label: str) -> str:
    parts = [region_label]
    if category:
        parts.append(category)
    parts.append(kind_label)
    return "📌 " + " | ".join(parts)


def build_qa_posts(source_filename: str, default_label: str, item: dict) -> list[dict]:
    date_str = clean_text(item.get("date"))
    if not is_within_window(date_str, MAX_AGE_HOURS):
        return []

    q_en = clean_text(item.get("question"))
    q_hi = clean_text(item.get("question_hi"))
    a_en = clean_text(item.get("answer"))
    a_hi = clean_text(item.get("answer_hi"))
    if not (q_en and q_hi and a_en and a_hi):
        return []

    facts_en = clean_list(item.get("additional_facts"))
    facts_hi = clean_list(item.get("additional_facts_hi"))

    region_label = map_region_label(clean_text(item.get("region")), source_filename, default_label)
    category = clean_text(item.get("category"))
    meta_line = f"🗓 {date_str}" if date_str else ""
    base_id = make_entry_id(source_filename, "qa", date_str, q_en, q_hi)

    facts_en_text = "Additional Facts:\n" + "\n".join(f"➤ {f}" for f in facts_en[:2]) if facts_en else ""
    facts_hi_text = "अतिरिक्त तथ्य:\n" + "\n".join(f"➤ {f}" for f in facts_hi[:2]) if facts_hi else ""

    header_en = build_header(region_label, category, "Q&A • EN")
    message_en = trim_to_limit(
        "\n\n".join(
            [p for p in [f"{header_en}\n🇬🇧 Q: {q_en}\nAns: {a_en}", facts_en_text, meta_line, DISCLAIMER] if p]
        ),
        MAX_FB_CHARS,
    )
    caption_en = trim_to_limit(f"{header_en}\n\n🇬🇧 {q_en}\n\n{DISCLAIMER}", MAX_FB_CHARS)

    header_hi = build_header(region_label, category, "Q&A • HI")
    message_hi = trim_to_limit(
        "\n\n".join(
            [p for p in [f"{header_hi}\n🇮🇳 प्रश्न: {q_hi}\nउत्तर: {a_hi}", facts_hi_text, meta_line, DISCLAIMER] if p]
        ),
        MAX_FB_CHARS,
    )
    caption_hi = trim_to_limit(f"{header_hi}\n\n🇮🇳 {q_hi}\n\n{DISCLAIMER}", MAX_FB_CHARS)

    tokens_en = sorted(normalize_tokens(f"{q_en} {a_en}"))
    tokens_hi = sorted(normalize_tokens(f"{q_hi} {a_hi}"))

    return [
        {
            "id": f"{base_id}:en",
            "content_hash": make_content_hash("qa_en", f"{q_en} {a_en}", ""),
            "kind": "qa_single",
            "lang": "en",
            "kind_label": "Q&A",
            "label": region_label,
            "category": category,
            "title_en": f"Q: {q_en}",
            "title_hi": "",
            "answer_en": a_en,
            "answer_hi": "",
            "facts_en": facts_en,
            "facts_hi": [],
            "details_en": "",
            "details_hi": "",
            "message": message_en,
            "caption": caption_en,
            "tokens": tokens_en,
            "similarity_group": f"{source_filename}:qa:en",
            "date": date_str,
        },
        {
            "id": f"{base_id}:hi",
            "content_hash": make_content_hash("qa_hi", "", f"{q_hi} {a_hi}"),
            "kind": "qa_single",
            "lang": "hi",
            "kind_label": "Q&A",
            "label": region_label,
            "category": category,
            "title_en": "",
            "title_hi": f"प्रश्न: {q_hi}",
            "answer_en": "",
            "answer_hi": a_hi,
            "facts_en": [],
            "facts_hi": facts_hi,
            "details_en": "",
            "details_hi": "",
            "message": message_hi,
            "caption": caption_hi,
            "tokens": tokens_hi,
            "similarity_group": f"{source_filename}:qa:hi",
            "date": date_str,
        },
    ]


def build_detailed_posts(source_filename: str, default_label: str, item: dict) -> list[dict]:
    date_str = clean_text(item.get("date"))
    if not is_within_window(date_str, MAX_AGE_HOURS):
        return []

    title_en = clean_text(item.get("title"))
    title_hi = clean_text(item.get("title_hi"))
    details_en = strip_pib_urls(clean_text(item.get("details")))
    details_hi = strip_pib_urls(clean_text(item.get("details_hi")))
    if not (title_en and title_hi and details_en and details_hi):
        return []

    region_label = map_region_label(clean_text(item.get("region")), source_filename, default_label)
    category = clean_text(item.get("category"))
    meta_line = f"🗓 {date_str}" if date_str else ""
    base_id = make_entry_id(source_filename, "detailed", date_str, title_en, title_hi)

    tokens_en = sorted(normalize_tokens(f"{title_en} {details_en}"))
    tokens_hi = sorted(normalize_tokens(f"{title_hi} {details_hi}"))

    header_en = build_header(region_label, category, "Detailed • EN")
    caption_en = trim_to_limit(f"{header_en}\n\n🇬🇧 {title_en}\n\n{DISCLAIMER}", MAX_FB_CHARS)
    message_en = trim_to_limit(
        "\n\n".join([p for p in [f"{header_en}\n🇬🇧 {title_en}\n{details_en}", meta_line, DISCLAIMER] if p]),
        MAX_FB_CHARS,
    )

    header_hi = build_header(region_label, category, "Detailed • HI")
    caption_hi = trim_to_limit(f"{header_hi}\n\n🇮🇳 {title_hi}\n\n{DISCLAIMER}", MAX_FB_CHARS)
    message_hi = trim_to_limit(
        "\n\n".join([p for p in [f"{header_hi}\n🇮🇳 {title_hi}\n{details_hi}", meta_line, DISCLAIMER] if p]),
        MAX_FB_CHARS,
    )

    return [
        {
            "id": f"{base_id}:en",
            "content_hash": make_content_hash("detailed_en", f"{title_en} {details_en}", ""),
            "kind": "detailed_single",
            "lang": "en",
            "kind_label": "Detailed",
            "label": region_label,
            "category": category,
            "title_en": title_en,
            "title_hi": "",
            "answer_en": "",
            "answer_hi": "",
            "facts_en": [],
            "facts_hi": [],
            "details_en": details_en,
            "details_hi": "",
            "message": message_en,
            "caption": caption_en,
            "tokens": tokens_en,
            "similarity_group": f"{source_filename}:detailed:en",
            "date": date_str,
        },
        {
            "id": f"{base_id}:hi",
            "content_hash": make_content_hash("detailed_hi", "", f"{title_hi} {details_hi}"),
            "kind": "detailed_single",
            "lang": "hi",
            "kind_label": "Detailed",
            "label": region_label,
            "category": category,
            "title_en": "",
            "title_hi": title_hi,
            "answer_en": "",
            "answer_hi": "",
            "facts_en": [],
            "facts_hi": [],
            "details_en": "",
            "details_hi": details_hi,
            "message": message_hi,
            "caption": caption_hi,
            "tokens": tokens_hi,
            "similarity_group": f"{source_filename}:detailed:hi",
            "date": date_str,
        },
    ]


def load_posts_from_source(source_filename: str, default_label: str) -> list[dict]:
    path = Path(source_filename)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return []

    posts: list[dict] = []
    for key, builder in (("short_notes", build_qa_posts), ("items", build_detailed_posts)):
        entries = data.get(key)
        if isinstance(entries, list):
            for item in entries:
                if isinstance(item, dict):
                    posts.extend(builder(source_filename, default_label, item))
    return posts


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"posted_ids": [], "content_hashes": [], "fingerprints": []}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return {"posted_ids": [str(x) for x in raw], "content_hashes": [], "fingerprints": []}
    if isinstance(raw, dict):
        return {
            "posted_ids": [str(x) for x in raw.get("posted_ids", []) if isinstance(x, str)],
            "content_hashes": [str(x) for x in raw.get("content_hashes", []) if isinstance(x, str)],
            "fingerprints": [
                fp for fp in raw.get("fingerprints", [])
                if isinstance(fp, dict) and isinstance(fp.get("tokens"), list)
            ],
        }
    return {"posted_ids": [], "content_hashes": [], "fingerprints": []}


def save_state(path: Path, posted_ids: set[str], content_hashes: set[str], posted_fps: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    saved_state = {
        "posted_ids": sorted(posted_ids),
        "content_hashes": sorted(content_hashes)[-4000:],
        "fingerprints": posted_fps[-1500:],
    }
    path.write_text(json.dumps(saved_state, indent=2) + "\n", encoding="utf-8")


def is_similar_to_posted(
    tokens: set[str],
    similarity_group: str,
    posted_fps: list[dict],
    threshold: float,
) -> bool:
    if not tokens or threshold >= 1.0:
        return False
    for entry in posted_fps[-500:]:
        entry_group = entry.get("group")
        if not entry_group or entry_group != similarity_group:
            continue
        prev_tokens = set(entry.get("tokens", []))
        if jaccard_similarity(tokens, prev_tokens) >= threshold:
            return True
    return False


def format_graph_error(status_code: int, data: object, raw_text: str) -> str:
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        err = data["error"]
        parts = [
            f"HTTP {status_code}",
            f"type={err.get('type')}",
            f"code={err.get('code')}",
            f"subcode={err.get('error_subcode')}",
            f"message={err.get('message')}",
        ]
        if err.get("error_user_title") or err.get("error_user_msg"):
            parts.append(f"user_msg={err.get('error_user_title')}: {err.get('error_user_msg')}")
        if err.get("fbtrace_id"):
            parts.append(f"trace_id={err.get('fbtrace_id')}")
        return " | ".join(parts)
    return f"HTTP {status_code} | body={raw_text[:500]}"


def _check_graph_response(resp: requests.Response) -> dict:
    usage = resp.headers.get("X-App-Usage") or resp.headers.get("X-Business-Use-Case-Usage")
    if usage:
        print(f"Meta usage header: {usage}")

    data: object = {}
    if resp.content:
        try:
            data = resp.json()
        except ValueError:
            data = {}

    err_code = data.get("error", {}).get("code") if isinstance(data, dict) and isinstance(data.get("error"), dict) else None
    if resp.status_code == 429 or err_code in THROTTLE_CODES:
        raise RuntimeError(f"Graph API throttled: {format_graph_error(resp.status_code, data, resp.text)}")
    if resp.status_code >= 400 or (isinstance(data, dict) and "error" in data):
        raise RuntimeError(f"Graph API error: {format_graph_error(resp.status_code, data, resp.text)}")
    return data if isinstance(data, dict) else {}


def publish_text_post(page_id: str, token: str, message: str) -> None:
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{page_id}/feed"
    resp = requests.post(url, data={"message": message, "access_token": token}, timeout=30)
    _check_graph_response(resp)


def upload_photo(page_id: str, token: str, image_path: Path, caption: str | None = None) -> str:
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{page_id}/photos"
    data = {"access_token": token}
    if caption is None:
        data["published"] = "false"
    else:
        data["published"] = "true"
        data["caption"] = caption
    mime_type = "image/jpeg" if image_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    with image_path.open("rb") as fh:
        resp = requests.post(
            url,
            data=data,
            files={"source": (image_path.name, fh, mime_type)},
            timeout=60,
        )
    resp_data = _check_graph_response(resp)
    media_id = resp_data.get("id")
    if not media_id:
        raise RuntimeError(f"Graph API photo upload missing id: {resp_data}")
    return str(media_id)


def publish_single_photo_post(page_id: str, token: str, image_path: Path, caption: str) -> None:
    if USE_FEED_ATTACHED_MEDIA:
        try:
            media_id = upload_photo(page_id, token, image_path, caption=None)
            url = f"https://graph.facebook.com/{GRAPH_VERSION}/{page_id}/feed"
            payload = {
                "message": caption,
                "published": "true",
                "attached_media[0]": json.dumps({"media_fbid": media_id}),
                "access_token": token,
            }
            resp = requests.post(url, data=payload, timeout=30)
            resp_data = _check_graph_response(resp)
            print(f"Published to /feed post_id={resp_data.get('id')} media_id={media_id}")
            return
        except RuntimeError as exc:
            if "throttled" in str(exc).lower():
                raise
            print(f"WARN: /feed attached_media failed ({exc}); falling back to /photos publish.")

    photo_id = upload_photo(page_id, token, image_path, caption=caption)
    print(f"Published to /photos photo_id={photo_id}")


def main() -> None:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    page_id = os.environ.get("FACEBOOK_PAGE_ID", "").strip()
    token = os.environ.get("FACEBOOK_ACCESS_TOKEN", "").strip()
    if not page_id or not token:
        raise RuntimeError("Missing FACEBOOK_PAGE_ID or FACEBOOK_ACCESS_TOKEN environment variable.")

    state = load_state(STATE_FILE)
    posted_ids = set(state["posted_ids"])
    content_hashes = set(state["content_hashes"])
    posted_fps = state["fingerprints"]

    published_count = 0
    skipped_dup = 0
    skipped_sim = 0
    state_dirty = False
    fatal_exc: Exception | None = None

    with tempfile.TemporaryDirectory(prefix="fb_tiles_") as tmp_dir:
        tiles_dir = Path(tmp_dir)
        try:
            for source_filename, default_label in SOURCES:
                for post in load_posts_from_source(source_filename, default_label):
                    if _STOP_REQUESTED:
                        break
                    if MAX_POSTS_PER_RUN > 0 and published_count >= MAX_POSTS_PER_RUN:
                        break

                    post_id = post["id"]
                    content_hash = post["content_hash"]

                    if post_id in posted_ids or content_hash in content_hashes:
                        skipped_dup += 1
                        continue

                    token_set = set(post["tokens"])
                    if is_similar_to_posted(token_set, post["similarity_group"], posted_fps, SIMILARITY_THRESHOLD):
                        skipped_sim += 1
                        posted_ids.add(post_id)
                        content_hashes.add(content_hash)
                        state_dirty = True
                        continue

                    if USE_IMAGE_TILES:
                        tiles = render_post_tiles(post, tiles_dir)
                        if not tiles:
                            raise RuntimeError(f"No image tile rendered for {post_id}")
                        print(f"Rendering {post_id} -> 1 tile ({tiles[0].name})")
                        publish_single_photo_post(page_id, token, tiles[0], post["caption"])
                    else:
                        publish_text_post(page_id, token, post["message"])

                    posted_ids.add(post_id)
                    content_hashes.add(content_hash)
                    posted_fps.append({
                        "date": post["date"],
                        "group": post["similarity_group"],
                        "tokens": post["tokens"],
                    })
                    published_count += 1
                    state_dirty = True
                    print(f"Published {post_id} [{post['label']}/{post['lang']}] tiles={USE_IMAGE_TILES}")
                    save_state(STATE_FILE, posted_ids, content_hashes, posted_fps)

                    if POST_DELAY_SECONDS > 0:
                        time.sleep(POST_DELAY_SECONDS)

                if _STOP_REQUESTED or (MAX_POSTS_PER_RUN > 0 and published_count >= MAX_POSTS_PER_RUN):
                    break
        except Exception as exc:
            fatal_exc = exc
        finally:
            if state_dirty:
                save_state(STATE_FILE, posted_ids, content_hashes, posted_fps)

    print(
        f"Done. Published={published_count}, SkippedExactDup={skipped_dup}, "
        f"SkippedSimilar={skipped_sim}, WindowHours={MAX_AGE_HOURS}, "
        f"Cap={MAX_POSTS_PER_RUN}, Stopped={_STOP_REQUESTED}"
    )
    if fatal_exc is not None:
        print(f"ERROR: {fatal_exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
