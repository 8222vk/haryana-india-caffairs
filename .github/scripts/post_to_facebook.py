import hashlib
import json
import os
import sys
import time
from pathlib import Path
import requests

GRAPH_VERSION = "v27.0"
STATE_FILE = Path(".github/fb_posted_ids.json")
SOURCES = [
    ("c_affairs.json", "Current Affairs"),
    ("pib.json", "National"),
]
DISCLAIMER = (
    "Disclaimer: Independent educational/utility post by Up to Date "
    "(com.vikram.uptodate), not a government source. Verify official details "
    "on .gov.in / .nic.in portals."
)

CATEGORY_KEYS = ("category", "tag", "section", "type", "region", "state")
EN_KEYS = ("title_en", "english", "en", "headline_en", "summary_en", "title")
HI_KEYS = ("title_hi", "hindi", "hi", "headline_hi", "summary_hi")
DESC_EN_KEYS = ("description_en", "summary_en", "body_en", "content_en", "description")
DESC_HI_KEYS = ("description_hi", "summary_hi", "body_hi", "content_hi")
LINK_KEYS = ("url", "link", "source_url")


def load_items(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("items", "updates", "data", "articles", "news"):
            if isinstance(data.get(key), list):
                return [x for x in data[key] if isinstance(x, dict)]
    return []


def first_non_empty(item: dict, keys: tuple[str, ...]) -> str:
    for k in keys:
        val = item.get(k)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def map_category(raw_category: str, default_label: str) -> str:
    if not raw_category:
        return default_label
    normalized = raw_category.strip().lower()
    if normalized == "india":
        return "India GK"
    if normalized == "haryana":
        return "Haryana GK"
    if normalized == "pib":
        return "National"
    return raw_category.strip()


def extract_bilingual(item: dict) -> tuple[str, str, str, str]:
    en_obj = item.get("en") if isinstance(item.get("en"), dict) else {}
    hi_obj = item.get("hi") if isinstance(item.get("hi"), dict) else {}

    en_title = first_non_empty(item, EN_KEYS) or first_non_empty(en_obj, ("title", "headline", "text"))
    hi_title = first_non_empty(item, HI_KEYS) or first_non_empty(hi_obj, ("title", "headline", "text"))

    en_desc = first_non_empty(item, DESC_EN_KEYS) or first_non_empty(en_obj, ("description", "summary", "body"))
    hi_desc = first_non_empty(item, DESC_HI_KEYS) or first_non_empty(hi_obj, ("description", "summary", "body"))
    return en_title, en_desc, hi_title, hi_desc


def make_item_id(source_name: str, item: dict, en_title: str, hi_title: str) -> str:
    raw_id = item.get("id") or item.get("guid") or item.get("url") or f"{en_title}|{hi_title}"
    digest = hashlib.sha256(f"{source_name}:{raw_id}".encode("utf-8")).hexdigest()[:16]
    return f"{source_name}:{digest}"


def publish_post(page_id: str, token: str, message: str, link: str = "") -> None:
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{page_id}/feed"
    payload = {"message": message, "access_token": token}
    if link:
        payload["link"] = link
    resp = requests.post(url, data=payload, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    if "error" in data:
        raise RuntimeError(f"Graph API error: {data['error']}")


def main() -> None:
    page_id = os.environ["FACEBOOK_PAGE_ID"].strip()
    token = os.environ["FACEBOOK_ACCESS_TOKEN"].strip()

    posted = set(json.loads(STATE_FILE.read_text(encoding="utf-8"))) if STATE_FILE.exists() else set()
    published_count = 0

    for filename, default_label in SOURCES:
        items = load_items(Path(filename))
        for item in items:
            en_title, en_desc, hi_title, hi_desc = extract_bilingual(item)
            if not (en_title and hi_title):
                continue

            item_id = make_item_id(filename, item, en_title, hi_title)
            if item_id in posted:
                continue

            raw_cat = first_non_empty(item, CATEGORY_KEYS)
            label = map_category(raw_cat, default_label)

            link = first_non_empty(item, LINK_KEYS)
            safe_link = link if (link and "pib" not in link.lower()) else ""

            parts = [f"📌 {label} Update"]
            parts.append(f"🇬🇧 {en_title}" + (f"\n{en_desc}" if en_desc else ""))
            parts.append(f"🇮🇳 {hi_title}" + (f"\n{hi_desc}" if hi_desc else ""))
            if safe_link:
                parts.append(f"🔗 {safe_link}")
            parts.append(DISCLAIMER)
            message = "\n\n".join(parts)

            publish_post(page_id, token, message, link=safe_link)
            posted.add(item_id)
            published_count += 1
            print(f"Published {item_id} [{label}]")
            time.sleep(2)

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(sorted(posted), indent=2) + "\n", encoding="utf-8")
    print(f"Done. Total new posts published: {published_count}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
