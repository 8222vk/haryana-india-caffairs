import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

GRAPH_VERSION = "v27.0"
STATE_FILE = Path(".github/fb_posted_ids.json")
MAX_FB_CHARS = 6000
MAX_POSTS_PER_RUN = int(os.environ.get("MAX_POSTS_PER_RUN", "0"))  # 0 = publish all new items
MAX_AGE_DAYS = int(os.environ.get("MAX_AGE_DAYS", "7"))
SIMILARITY_THRESHOLD = float(os.environ.get("SIMILARITY_THRESHOLD", "0.72"))

IST = timezone(timedelta(hours=5, minutes=30))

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


def clean_text(val: object) -> str:
    return val.strip() if isinstance(val, str) else ""


def clean_list(val: object) -> list[str]:
    if not isinstance(val, list):
        return []
    return [x.strip() for x in val if isinstance(x, str) and x.strip()]


def parse_item_date(date_str: str) -> datetime | None:
    if not date_str:
        return None
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(date_str.strip(), fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def is_within_window(date_str: str, max_age_days: int) -> bool:
    if max_age_days <= 0:
        return True
    dt = parse_item_date(date_str)
    if dt is None:
        return True
    cutoff = datetime.now(IST) - timedelta(days=max_age_days)
    return dt >= cutoff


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


def format_facts(facts_en: list[str], facts_hi: list[str]) -> str:
    blocks = []
    if facts_en:
        blocks.append("Additional Facts (EN):\n" + "\n".join(f"➤ {f}" for f in facts_en[:3]))
    if facts_hi:
        blocks.append("अतिरिक्त तथ्य (HI):\n" + "\n".join(f"➤ {f}" for f in facts_hi[:3]))
    return "\n\n".join(blocks)


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"posted_ids": [], "fingerprints": []}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return {"posted_ids": [str(x) for x in raw], "fingerprints": []}
    if isinstance(raw, dict):
        return {
            "posted_ids": [str(x) for x in raw.get("posted_ids", []) if isinstance(x, str)],
            "fingerprints": [
                fp for fp in raw.get("fingerprints", [])
                if isinstance(fp, dict) and isinstance(fp.get("tokens"), list)
            ],
        }
    return {"posted_ids": [], "fingerprints": []}


def is_similar_to_posted(tokens: set[str], posted_fps: list[dict], threshold: float) -> bool:
    if not tokens or threshold >= 1.0:
        return False
    for entry in posted_fps[-500:]:
        prev_tokens = set(entry.get("tokens", []))
        if jaccard_similarity(tokens, prev_tokens) >= threshold:
            return True
    return False


def build_qa_post(source_filename: str, default_label: str, item: dict) -> dict | None:
    date_str = clean_text(item.get("date"))
    if not is_within_window(date_str, MAX_AGE_DAYS):
        return None

    q_en = clean_text(item.get("question"))
    q_hi = clean_text(item.get("question_hi"))
    a_en = clean_text(item.get("answer"))
    a_hi = clean_text(item.get("answer_hi"))
    if not (q_en and q_hi and a_en and a_hi):
        return None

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
    tokens = normalize_tokens(f"{q_en} {a_en}")
    return {
        "id": make_entry_id(source_filename, "qa", date_str, q_en, q_hi),
        "label": region_label,
        "message": message,
        "tokens": sorted(tokens),
        "date": date_str,
    }


def build_detailed_post(source_filename: str, default_label: str, item: dict) -> dict | None:
    date_str = clean_text(item.get("date"))
    if not is_within_window(date_str, MAX_AGE_DAYS):
        return None

    title_en = clean_text(item.get("title"))
    title_hi = clean_text(item.get("title_hi"))
    details_en = strip_pib_urls(clean_text(item.get("details")))
    details_hi = strip_pib_urls(clean_text(item.get("details_hi")))
    if not (title_en and title_hi and details_en and details_hi):
        return None

    region_label = map_region_label(clean_text(item.get("region")), source_filename, default_label)
    category = clean_text(item.get("category"))
    header = f"📌 {region_label} • {category} • Detailed" if category else f"📌 {region_label} • Detailed"
    if date_str:
        header = f"{header} ({date_str})"

    en_block = f"🇬🇧 {title_en}\n{details_en}"
    hi_block = f"🇮🇳 {title_hi}\n{details_hi}"
    message = trim_to_limit("\n\n".join([header, en_block, hi_block, DISCLAIMER]), MAX_FB_CHARS)

    tokens = normalize_tokens(title_en)
    return {
        "id": make_entry_id(source_filename, "detailed", date_str, title_en, title_hi),
        "label": region_label,
        "message": message,
        "tokens": sorted(tokens),
        "date": date_str,
    }


def load_posts_from_source(source_filename: str, default_label: str) -> list[dict]:
    path = Path(source_filename)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return []

    posts: list[dict] = []

    # 1. Q&A cards (short_notes)
    short_notes = data.get("short_notes")
    if isinstance(short_notes, list):
        for item in short_notes:
            if isinstance(item, dict):
                built = build_qa_post(source_filename, default_label, item)
                if built:
                    posts.append(built)

    # 2. Detailed notes (items) — excludes any long-form notes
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

    state = load_state(STATE_FILE)
    posted_ids = set(state["posted_ids"])
    posted_fps = state["fingerprints"]

    published_count = 0
    skipped_dup = 0
    skipped_sim = 0

    for source_filename, default_label in SOURCES:
        for post in load_posts_from_source(source_filename, default_label):
            if MAX_POSTS_PER_RUN > 0 and published_count >= MAX_POSTS_PER_RUN:
                break

            post_id = post["id"]
            if post_id in posted_ids:
                skipped_dup += 1
                continue

            token_set = set(post["tokens"])
            if is_similar_to_posted(token_set, posted_fps, SIMILARITY_THRESHOLD):
                skipped_sim += 1
                posted_ids.add(post_id)
                continue

            publish_post(page_id, token, post["message"])
            posted_ids.add(post_id)
            posted_fps.append({"date": post["date"], "tokens": post["tokens"]})
            published_count += 1
            print(f"Published {post_id} [{post['label']}]")
            time.sleep(2)

        if MAX_POSTS_PER_RUN > 0 and published_count >= MAX_POSTS_PER_RUN:
            break

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    saved_state = {
        "posted_ids": sorted(posted_ids),
        "fingerprints": posted_fps[-1000:],
    }
    STATE_FILE.write_text(json.dumps(saved_state, indent=2) + "\n", encoding="utf-8")
    print(
        f"Done. Published={published_count}, SkippedExactDup={skipped_dup}, "
        f"SkippedSimilar={skipped_sim}, Cap={MAX_POSTS_PER_RUN}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
