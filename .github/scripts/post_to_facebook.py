import hashlib
import json
import os
import sys
import time
from pathlib import Path
import requests

GRAPH_VERSION = "v27.0"
STATE_FILE = Path(".github/fb_posted_ids.json")
MAX_FB_CHARS = 6000

SOURCES = [
    ("c_affairs.json", "India GK"),
    ("pib.json", "National"),
]

DISCLAIMER = (
    "Disclaimer: Independent educational/utility post by Up to Date "
    "(com.vikram.uptodate), not a government source. Verify official details "
    "on .gov.in / .nic.in portals."
)


def clean_text(val: object) -> str:
    return val.strip() if isinstance(val, str) else ""


def clean_list(val: object) -> list[str]:
    if not isinstance(val, list):
        return []
    return [x.strip() for x in val if isinstance(x, str) and x.strip()]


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


def make_entry_id(source_filename: str, kind: str, date_str: str, en_key: str, hi_key: str) -> str:
    raw = f"{source_filename}|{kind}|{date_str}|{en_key}|{hi_key}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"{source_filename}:{kind}:{digest}"


def format_facts(facts_en: list[str], facts_hi: list[str]) -> str:
    blocks = []
    if facts_en:
        blocks.append("Additional Facts (EN):\n" + "\n".join(f"➤ {f}" for f in facts_en[:3]))
    if facts_hi:
        blocks.append("अतिरिक्त तथ्य (HI):\n" + "\n".join(f"➤ {f}" for f in facts_hi[:3]))
    return "\n\n".join(blocks)


def build_qa_post(source_filename: str, default_label: str, item: dict) -> tuple[str, str, str] | None:
    q_en = clean_text(item.get("question"))
    q_hi = clean_text(item.get("question_hi"))
    a_en = clean_text(item.get("answer"))
    a_hi = clean_text(item.get("answer_hi"))
    if not (q_en and q_hi and a_en and a_hi):
        return None

    date_str = clean_text(item.get("date"))
    region_label = map_region_label(clean_text(item.get("region")), source_filename, default_label)
    category = clean_text(item.get("category"))
    header = f"📌 {region_label} • {category} • Q&A" if category else f"📌 {region_label} • Q&A"
    if date_str:
        header = f"{header} ({date_str})"

    en_block = f"🇬🇧 Q: {q_en}\nAns: {a_en}"
    hi_block = f"🇮🇳 प्रश्न: {q_hi}\nउत्तर: {a_hi}"
    facts_block = format_facts(
        clean_list(item.get("additional_facts")),
        clean_list(item.get("additional_facts_hi")),
    )

    parts = [header, en_block, hi_block]
    if facts_block:
        parts.append(facts_block)
    parts.append(DISCLAIMER)

    message = trim_to_limit("\n\n".join(parts), MAX_FB_CHARS)
    entry_id = make_entry_id(source_filename, "qa", date_str, q_en, q_hi)
    return entry_id, region_label, message


def build_detailed_post(source_filename: str, default_label: str, item: dict) -> tuple[str, str, str] | None:
    title_en = clean_text(item.get("title"))
    title_hi = clean_text(item.get("title_hi"))
    details_en = strip_pib_urls(clean_text(item.get("details")))
    details_hi = strip_pib_urls(clean_text(item.get("details_hi")))
    if not (title_en and title_hi and details_en and details_hi):
        return None

    date_str = clean_text(item.get("date"))
    region_label = map_region_label(clean_text(item.get("region")), source_filename, default_label)
    category = clean_text(item.get("category"))
    header = f"📌 {region_label} • {category} • Detailed" if category else f"📌 {region_label} • Detailed"
    if date_str:
        header = f"{header} ({date_str})"

    en_block = f"🇬🇧 {title_en}\n{details_en}"
    hi_block = f"🇮🇳 {title_hi}\n{details_hi}"
    message = trim_to_limit("\n\n".join([header, en_block, hi_block, DISCLAIMER]), MAX_FB_CHARS)

    entry_id = make_entry_id(source_filename, "detailed", date_str, title_en, title_hi)
    return entry_id, region_label, message


def load_posts_from_source(source_filename: str, default_label: str) -> list[tuple[str, str, str]]:
    path = Path(source_filename)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return []

    posts: list[tuple[str, str, str]] = []

    # 1. Q&A cards (short_notes)
    short_notes = data.get("short_notes")
    if isinstance(short_notes, list):
        for item in short_notes:
            if isinstance(item, dict):
                built = build_qa_post(source_filename, default_label, item)
                if built:
                    posts.append(built)

    # 2. Detailed notes (items) — explicitly excludes any long-form sections
    items = data.get("items")
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                built = build_detailed_post(source_filename, default_label, item)
                if built:
                    posts.append(built)

    return posts


def publish_post(page_id: str, token: str, message: str) -> None:
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{page_id}/feed"
    payload = {"message": message, "access_token": token}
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

    for source_filename, default_label in SOURCES:
        for entry_id, label, message in load_posts_from_source(source_filename, default_label):
            if entry_id in posted:
                continue

            publish_post(page_id, token, message)
            posted.add(entry_id)
            published_count += 1
            print(f"Published {entry_id} [{label}]")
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
