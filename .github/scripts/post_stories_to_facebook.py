import json
import os
import signal
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import requests

import post_to_facebook as fb
from render_card import render_story_tile

STATE_FILE = Path(".github/fb_stories_state.json")
STORIES_PER_RUN = int(os.environ.get("STORIES_PER_RUN", "2"))
MAX_STORIES_PER_DAY = int(os.environ.get("MAX_STORIES_PER_DAY", "4"))
STORY_DELAY_SECONDS = float(os.environ.get("STORY_DELAY_SECONDS", "15"))
STORY_MIN_GAP_HOURS = float(os.environ.get("STORY_MIN_GAP_HOURS", "6"))
STORY_MAX_AGE_HOURS = float(os.environ.get("STORY_MAX_AGE_HOURS", "48"))
SIMILARITY_THRESHOLD = float(os.environ.get("SIMILARITY_THRESHOLD", "0.40"))
STORY_TIME_WINDOWS_RAW = os.environ.get("STORY_TIME_WINDOWS", "morning:6-13,evening:16-23")
ENFORCE_TIME_WINDOWS = os.environ.get("ENFORCE_TIME_WINDOWS", "true").strip().lower() in {
    "1",
    "true",
    "yes",
}
FORCE_RUN = os.environ.get("FORCE_RUN", "false").strip().lower() in {"1", "true", "yes"}

_STOP_REQUESTED = False


def _handle_stop(signum: int, frame: object) -> None:
    global _STOP_REQUESTED
    _STOP_REQUESTED = True
    print(f"Received signal {signum}; finishing checkpoint before exit.", file=sys.stderr)


def parse_time_windows(raw: str) -> list[tuple[str, int, int]]:
    """Parse 'morning:6-13,evening:16-23' into half-open [start, end) IST hour windows."""
    windows: list[tuple[str, int, int]] = []
    for chunk in (raw or "").split(","):
        part = chunk.strip()
        if not part or ":" not in part or "-" not in part:
            continue
        name, span = part.split(":", 1)
        start_s, end_s = span.split("-", 1)
        try:
            start_h = int(start_s.strip())
            end_h = int(end_s.strip())
        except ValueError:
            continue
        if name.strip() and 0 <= start_h < end_h <= 24:
            windows.append((name.strip(), start_h, end_h))
    return windows


def active_slot(now_ist: datetime, windows: list[tuple[str, int, int]]) -> str | None:
    for name, start_h, end_h in windows:
        if start_h <= now_ist.hour < end_h:
            return name
    return None


def load_story_state(path: Path, today_ist: str) -> dict:
    empty = {
        "date_ist": today_ist,
        "count_today": 0,
        "slot_counts": {},
        "last_batch_at_ist": "",
        "posted_ids": [],
        "content_hashes": [],
        "fingerprints": [],
    }
    if not path.exists():
        return empty
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return empty

    saved_date = str(raw.get("date_ist") or "")
    if saved_date == today_ist:
        count_today = int(raw.get("count_today") or 0)
        slot_counts = {
            str(k): int(v)
            for k, v in (raw.get("slot_counts") or {}).items()
            if isinstance(k, str) and isinstance(v, (int, float))
        }
    else:
        count_today = 0
        slot_counts = {}

    return {
        "date_ist": today_ist,
        "count_today": count_today,
        "slot_counts": slot_counts,
        "last_batch_at_ist": str(raw.get("last_batch_at_ist") or ""),
        "posted_ids": [str(x) for x in raw.get("posted_ids", []) if isinstance(x, str)],
        "content_hashes": [str(x) for x in raw.get("content_hashes", []) if isinstance(x, str)],
        "fingerprints": [
            fp for fp in raw.get("fingerprints", [])
            if isinstance(fp, dict) and isinstance(fp.get("tokens"), list)
        ],
    }


def save_story_state(
    path: Path,
    date_ist: str,
    count_today: int,
    slot_counts: dict[str, int],
    last_batch_at_ist: str,
    posted_ids: set[str],
    content_hashes: set[str],
    posted_fps: list[dict],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "date_ist": date_ist,
        "count_today": count_today,
        "slot_counts": slot_counts,
        "last_batch_at_ist": last_batch_at_ist,
        "posted_ids": sorted(posted_ids)[-4000:],
        "content_hashes": sorted(content_hashes)[-4000:],
        "fingerprints": posted_fps[-1500:],
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def hours_since(iso_ts: str, now_ist: datetime) -> float | None:
    if not iso_ts:
        return None
    try:
        prev = datetime.fromisoformat(iso_ts)
        if prev.tzinfo is None:
            prev = prev.replace(tzinfo=fb.IST)
        return (now_ist - prev.astimezone(fb.IST)).total_seconds() / 3600.0
    except ValueError:
        return None


def compute_batch_plan(
    state: dict,
    now_ist: datetime,
    windows: list[tuple[str, int, int]],
    stories_per_run: int,
    max_per_day: int,
    min_gap_hours: float,
    enforce_windows: bool,
    force_run: bool,
) -> tuple[int, str | None, str]:
    """Return (target_count, slot_name, reason)."""
    if stories_per_run <= 0:
        return 0, None, "STORIES_PER_RUN <= 0"

    slot_name = active_slot(now_ist, windows)
    if force_run:
        return stories_per_run, slot_name or "manual", "FORCE_RUN enabled"

    count_today = state["count_today"]
    if count_today >= max_per_day:
        return 0, slot_name, f"Daily cap reached ({count_today}/{max_per_day})"

    if enforce_windows:
        if not windows:
            return 0, None, "No valid STORY_TIME_WINDOWS configured"
        if slot_name is None:
            return 0, None, f"Outside IST Story windows (hour={now_ist.hour:02d})"
        slot_done = state["slot_counts"].get(slot_name, 0)
        if slot_done >= stories_per_run:
            return 0, slot_name, f"Slot '{slot_name}' already completed ({slot_done}/{stories_per_run})"
        remaining_in_slot = stories_per_run - slot_done
        resuming_slot = slot_done > 0
    else:
        slot_name = slot_name or f"adhoc_{now_ist.strftime('%H%M')}"
        remaining_in_slot = stories_per_run
        resuming_slot = False

    if not resuming_slot and min_gap_hours > 0:
        elapsed = hours_since(state.get("last_batch_at_ist", ""), now_ist)
        if elapsed is not None and elapsed < min_gap_hours:
            return (
                0,
                slot_name,
                f"Min gap not met ({elapsed:.2f}h < {min_gap_hours:.2f}h since last batch)",
            )

    target = min(remaining_in_slot, max_per_day - count_today)
    return target, slot_name, "ready"


def load_story_candidates() -> list[dict]:
    fb.MAX_AGE_HOURS = STORY_MAX_AGE_HOURS
    indexed: list[tuple[int, float, int, dict]] = []
    idx = 0
    for source_filename, default_label in fb.SOURCES:
        for post in fb.load_posts_from_source(source_filename, default_label):
            kind_priority = 0 if post.get("kind") == "qa_single" else 1
            dt = fb.parse_item_date(post.get("date", ""))
            ts = dt.timestamp() if dt is not None else 0.0
            indexed.append((kind_priority, -ts, idx, post))
            idx += 1
    # Prefer Hindi Q&A items and newest dates first.
    indexed.sort(key=lambda row: (row[0], row[1], row[2]))
    return [row[3] for row in indexed]


def publish_photo_story(page_id: str, token: str, image_path: Path) -> str:
    # Step 1: upload image unpublished to /{page_id}/photos
    media_id = fb.upload_photo(page_id, token, image_path, caption=None)
    # Step 2: publish as a Page Story via /{page_id}/photo_stories (never fall back to /feed)
    url = f"https://graph.facebook.com/{fb.GRAPH_VERSION}/{page_id}/photo_stories"
    resp = requests.post(
        url,
        data={"photo_id": media_id, "access_token": token},
        timeout=30,
    )
    resp_data = fb._check_graph_response(resp)
    story_post_id = resp_data.get("post_id")
    if not resp_data.get("success") and not story_post_id:
        raise RuntimeError(f"Graph API photo_stories unexpected response: {resp_data}")
    print(f"Published Story post_id={story_post_id} media_id={media_id}")
    return str(story_post_id or media_id)


def main() -> None:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    now_ist = datetime.now(fb.IST)
    today_ist = now_ist.strftime("%Y-%m-%d")
    windows = parse_time_windows(STORY_TIME_WINDOWS_RAW)
    state = load_story_state(STATE_FILE, today_ist)

    target_count, slot_name, reason = compute_batch_plan(
        state=state,
        now_ist=now_ist,
        windows=windows,
        stories_per_run=STORIES_PER_RUN,
        max_per_day=MAX_STORIES_PER_DAY,
        min_gap_hours=STORY_MIN_GAP_HOURS,
        enforce_windows=ENFORCE_TIME_WINDOWS,
        force_run=FORCE_RUN,
    )
    if target_count <= 0:
        print(
            f"Skipping Stories run ({reason}). "
            f"date_ist={today_ist} count_today={state['count_today']}/{MAX_STORIES_PER_DAY} "
            f"slot_counts={state['slot_counts']}"
        )
        return

    page_id = os.environ.get("FACEBOOK_PAGE_ID", "").strip()
    token = os.environ.get("FACEBOOK_ACCESS_TOKEN", "").strip()
    if not page_id or not token:
        raise RuntimeError("Missing FACEBOOK_PAGE_ID or FACEBOOK_ACCESS_TOKEN environment variable.")

    posted_ids = set(state["posted_ids"])
    content_hashes = set(state["content_hashes"])
    posted_fps = state["fingerprints"]
    count_today = state["count_today"]
    slot_counts = dict(state["slot_counts"])
    last_batch_at_ist = state["last_batch_at_ist"]
    assert slot_name is not None

    published_count = 0
    skipped_dup = 0
    skipped_sim = 0
    state_dirty = False
    fatal_exc: Exception | None = None

    with tempfile.TemporaryDirectory(prefix="fb_stories_") as tmp_dir:
        stories_dir = Path(tmp_dir)
        try:
            for post in load_story_candidates():
                if _STOP_REQUESTED or published_count >= target_count:
                    break

                post_id = post["id"]
                content_hash = post["content_hash"]
                if post_id in posted_ids or content_hash in content_hashes:
                    skipped_dup += 1
                    continue

                token_set = set(post["tokens"])
                tokens_hi = set(post.get("tokens_hi", []))
                tokens_en = set(post.get("tokens_en", []))
                if fb.is_similar_to_posted(
                    token_set,
                    post["similarity_group"],
                    posted_fps,
                    SIMILARITY_THRESHOLD,
                    tokens_hi=tokens_hi,
                    tokens_en=tokens_en,
                ):
                    skipped_sim += 1
                    posted_ids.add(post_id)
                    content_hashes.add(content_hash)
                    state_dirty = True
                    print(f"Skipped similar/duplicate Story {post_id}")
                    continue

                tiles = render_story_tile(post, stories_dir)
                if not tiles:
                    raise RuntimeError(f"No story image rendered for {post_id}")
                print(f"Rendering Story {post_id} -> {tiles[0].name} (slot={slot_name})")
                publish_photo_story(page_id, token, tiles[0])

                posted_ids.add(post_id)
                content_hashes.add(content_hash)
                posted_fps.append(fb.make_fingerprint(post))
                published_count += 1
                count_today += 1
                slot_counts[slot_name] = slot_counts.get(slot_name, 0) + 1
                last_batch_at_ist = datetime.now(fb.IST).isoformat(timespec="seconds")
                state_dirty = True

                save_story_state(
                    STATE_FILE,
                    today_ist,
                    count_today,
                    slot_counts,
                    last_batch_at_ist,
                    posted_ids,
                    content_hashes,
                    posted_fps,
                )

                if STORY_DELAY_SECONDS > 0 and published_count < target_count:
                    time.sleep(STORY_DELAY_SECONDS)
        except Exception as exc:
            fatal_exc = exc
        finally:
            if state_dirty:
                save_story_state(
                    STATE_FILE,
                    today_ist,
                    count_today,
                    slot_counts,
                    last_batch_at_ist,
                    posted_ids,
                    content_hashes,
                    posted_fps,
                )

    print(
        f"Done Stories. Published={published_count}/{target_count}, "
        f"CountToday={count_today}/{MAX_STORIES_PER_DAY}, Slot={slot_name}, "
        f"SkippedExactDup={skipped_dup}, SkippedSimilar={skipped_sim}, "
        f"WindowHours={STORY_MAX_AGE_HOURS}, Stopped={_STOP_REQUESTED}"
    )
    if fatal_exc is not None:
        print(f"ERROR: {fatal_exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
