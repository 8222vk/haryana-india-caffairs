import hashlib
import json
import os

PIB_PATH = "pib.json"
CA_PATH = "c_affairs.json"
OUT_PATH = "data/reel_detailed_queue.json"

DETAILED_CA_KEYS = (
    "long_form",
    "long_form_items",
    "detailed_items",
    "detailed_notes",
    "notes",
    "items",
)


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def content_key(source: str, date: str, title: str) -> str:
    raw = f"{source}|{date.strip()}|{title.strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def is_placeholder(title: str) -> bool:
    t = title.strip().lower()
    return not t or t.startswith("no pib events published") or t.startswith("no events published")


def format_reel_caption(title: str, date: str, category: str, region: str, details: str, url: str, limit: int = 1800) -> str:
    header = f"{title} ({date})" if date else title
    meta = f"{category} | {region}".strip(" |")
    parts = [header]
    if meta:
        parts.append(meta)
    parts.append("")
    parts.append(details.strip())
    if url:
        parts.append("")
        parts.append(f"Source: {url}")
    text = "\n".join(parts).strip()
    if len(text) > limit:
        text = text[: limit - 3].rsplit("\n", 1)[0].strip() + "..."
    return text


def build_queue(lang: str = "en"):
    queue = []
    seen = set()

    pib = load_json(PIB_PATH, {})
    for item in pib.get("items", []):
        if not isinstance(item, dict):
            continue
        raw_title = (item.get("title") or "").strip()
        title = (item.get("title_hi" if lang == "hi" else "title") or raw_title).strip()
        details = (item.get("details_hi" if lang == "hi" else "details") or item.get("details") or "").strip()
        if is_placeholder(title) or not details:
            continue
        date = (item.get("date") or "").strip()
        key = content_key("pib", date, raw_title or title)
        if key in seen:
            continue
        seen.add(key)
        region = (item.get("region") or "India").strip()
        category = (item.get("category") or "").strip()
        url = (item.get("official_source_url") or "").strip()
        queue.append({
            "content_key": key,
            "source": "pib",
            "date": date,
            "region": region,
            "category": category,
            "title": title,
            "details": details,
            "official_source_url": url,
            "reel_caption": format_reel_caption(title, date, category, region, details, url),
        })

    ca = load_json(CA_PATH, {})
    for section in DETAILED_CA_KEYS:
        entries = ca.get(section)
        if not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            # Skip short Q&A notes
            if item.get("question") and item.get("answer") and not (item.get("details") or item.get("details_hi") or item.get("body")):
                continue
            raw_title = (item.get("title") or item.get("headline") or "").strip()
            title = (item.get("title_hi" if lang == "hi" else "title") or raw_title).strip()
            details = (item.get("details_hi" if lang == "hi" else "details") or item.get("details") or item.get("body") or "").strip()
            if is_placeholder(title) or not details:
                continue
            date = (item.get("date") or "").strip()
            key = content_key("c_affairs", date, raw_title or title)
            if key in seen:
                continue
            seen.add(key)
            region = (item.get("region") or "India").strip()
            category = (item.get("category") or "").strip()
            url = (item.get("official_source_url") or "").strip()
            queue.append({
                "content_key": key,
                "source": f"c_affairs:{section}",
                "date": date,
                "region": region,
                "category": category,
                "title": title,
                "details": details,
                "official_source_url": url,
                "reel_caption": format_reel_caption(title, date, category, region, details, url),
            })

    os.makedirs(os.path.dirname(OUT_PATH) or ".", exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump({"lang": lang, "count": len(queue), "items": queue}, f, indent=2, ensure_ascii=False)
    print(f"Wrote {len(queue)} detailed items to {OUT_PATH}")


if __name__ == "__main__":
    lang_env = (os.environ.get("REEL_LANG") or "en").strip().lower()
    build_queue(lang="hi" if lang_env == "hi" else "en")
