import argparse
import hashlib
import json
import os
import sys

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

    # 1. pib.json -> detailed entries in `items`
    pib = load_json(PIB_PATH, {})
    for entry in pib.get("items", []):
        if not isinstance(entry, dict):
            continue
        title = (entry.get("title_hi" if lang == "hi" else "title") or entry.get("title") or "").strip()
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
            "content_key": compute_content_key("pib", date, entry.get("title") or title),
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
            title = (
                entry.get("title_hi" if lang == "hi" else "title")
                or entry.get("title")
                or entry.get("headline")
                or ""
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
                "content_key": compute_content_key("c_affairs", date, entry.get("title") or title),
            })

    return items


def build_caption(item: dict, max_len: int = 2000) -> str:
    lines = [
        f"{item['title']} ({item['date']})" if item["date"] else item["title"],
    ]
    if item["category"]:
        lines.append(f"Category: {item['category']} | {item['region']}")
    lines.append("")
    lines.append(item["details"].strip())
    if item["official_source_url"]:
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


def write_github_output(selected: dict, caption: str):
    out_path = os.environ.get("GITHUB_OUTPUT", "").strip()
    if not out_path:
        return
    with open(out_path, "a", encoding="utf-8") as f:
        f.write(f"content_key={selected['content_key']}\n")
        f.write(f"source={selected['source']}\n")
        f.write(f"date={selected['date']}\n")
        f.write("title<<EOF\n" + selected["title"] + "\nEOF\n")
        f.write("caption<<EOF\n" + caption + "\nEOF\n")


def main():
    parser = argparse.ArgumentParser(description="Select next unpublished detailed current affairs item.")
    parser.add_argument("--lang", choices=("en", "hi"), default="en")
    parser.add_argument("--max-caption-len", type=int, default=2000)
    parser.add_argument("--allow-repeat", action="store_true")
    args = parser.parse_args()

    state = load_json(STATE_PATH, {})
    published_keys = get_published_keys(state)
    candidates = collect_detailed_items(lang=args.lang)

    if not candidates:
        print("ERROR: No detailed items found in pib.json or detailed c_affairs.json arrays.", file=sys.stderr)
        sys.exit(1)

    selected = None
    if not args.allow_repeat:
        for item in candidates:
            if item["content_key"] not in published_keys:
                selected = item
                break

    if selected is None:
        if not args.allow_repeat:
            print("INFO: All detailed items have already been published.", file=sys.stderr)
            sys.exit(2)
        selected = candidates[0]

    caption = build_caption(selected, max_len=args.max_caption_len)
    manifest = {
        **selected,
        "caption": caption,
    }
    save_json(MANIFEST_PATH, manifest)
    write_github_output(selected, caption)

    print(json.dumps({
        "content_key": selected["content_key"],
        "source": selected["source"],
        "date": selected["date"],
        "title": selected["title"],
        "manifest_path": MANIFEST_PATH,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
