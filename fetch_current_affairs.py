import json
import os
import re
import time
import socket
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import feedparser
import requests
from bs4 import BeautifulSoup
from google import genai
from google.genai import types

IST = timezone(timedelta(hours=5, minutes=30))

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

DIRECT_NEWS_RSS_FEEDS = [
    ("PIB India", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3"),
    ("PIB Press Releases", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1"),
    ("The Hindu National", "https://www.thehindu.com/news/national/feeder/default.rss"),
    ("The Hindu Economy", "https://www.thehindu.com/business/Economy/feeder/default.rss"),
    ("The Hindu Sci-Tech", "https://www.thehindu.com/sci-tech/feeder/default.rss"),
    ("The Hindu Sport", "https://www.thehindu.com/sport/feeder/default.rss"),
    ("Indian Express India", "https://indianexpress.com/section/india/feed/"),
    ("Tribune India Haryana", "https://www.tribuneindia.com/rss/feed?catId=42"),
    ("Times of India Top", "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms"),
    ("LiveMint Economy", "https://www.livemint.com/rss/economy"),
    ("Economic Times Economy", "https://economictimes.indiatimes.com/news/economy/rssfeeds/1373380680.cms"),
    ("DD News National", "https://ddnews.gov.in/en/feed/"),
    ("AIR News India", "https://newsonair.gov.in/RSS/national.xml"),
]

ADDITIONAL_VERIFICATION_RSS_FEEDS = [
    ("PIB Releases R1", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1"),
    ("PIB Releases R3", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3"),
    ("DD News", "https://ddnews.gov.in/en/feed/"),
    ("AIR News", "https://newsonair.gov.in/RSS/national.xml"),
    ("The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss"),
    ("Indian Express", "https://indianexpress.com/section/india/feed/"),
    ("LiveMint", "https://www.livemint.com/rss/economy"),
    ("Economic Times", "https://economictimes.indiatimes.com/news/economy/rssfeeds/1373380680.cms"),
    ("Tribune Haryana", "https://www.tribuneindia.com/rss/feed?catId=42"),
]

# Used internally as context for Q&A, Detailed, and Long Form (NOT emitted as a separate Stats tab in JSON)
INTERNAL_STAT_RSS_QUERIES = [
    "MoSPI CPI IIP GDP GSDP release India",
    "RBI bulletin monetary policy liquidity inflation India",
    "Haryana Economic Survey Statistical Abstract GSDP",
    "India agricultural production MSP trade export statistics",
    "India health education survey census report SRS NFHS",
    "NITI Aayog index ranking report Haryana India",
]

OFFICIAL_DOMAINS = (
    ".gov.in",
    ".nic.in",
    ".ac.in",
    ".org.in",
    ".res.in",
    "pib.gov.in",
    "myscheme.gov.in",
    "india.gov.in",
    "haryana.gov.in",
    "prharyana.gov.in",
    "csharyana.gov.in",
    "haryanaassembly.gov.in",
    "haryanahealth.gov.in",
    "socialjusticehry.gov.in",
    "hsrlm.gov.in",
    "agriwelfare.gov.in",
    "agristack.gov.in",
    "mohfw.gov.in",
    "moef.gov.in",
    "moes.gov.in",
    "mines.gov.in",
    "gsi.gov.in",
    "zsi.gov.in",
    "bsip.res.in",
    "asi.nic.in",
    "caqm.nic.in",
    "education.gov.in",
    "yas.gov.in",
    "rural.nic.in",
    "labour.gov.in",
    "commerce.gov.in",
    "mod.gov.in",
    "rbi.org.in",
    "indiacode.nic.in",
    "legislative.gov.in",
    "sansad.in",
    "mea.gov.in",
    "highcourtchd.gov.in",
    "delhihighcourt.nic.in",
    "greentribunal.gov.in",
    "upsc.gov.in",
    "upsconline.nic.in",
    "ssc.gov.in",
    "hssc.gov.in",
    "hpsc.gov.in",
    "hbse.gov.in",
    "ibps.in",
    "nta.ac.in",
    "indiapost.gov.in",
    "indianrailways.gov.in",
    "dsssb.delhi.gov.in",
    "sssc.uk.gov.in",
    "isro.gov.in",
    "drdo.gov.in",
    "niti.gov.in",
    "sebi.gov.in",
    "epfindia.gov.in",
    "uidai.gov.in",
    "censusindia.gov.in",
    "mha.gov.in",
    "mof.gov.in",
    "indiabudget.gov.in",
    "nhai.gov.in",
    "dst.gov.in",
    "meity.gov.in",
    "ayush.gov.in",
    "icmr.gov.in",
    "csir.res.in",
    "icar.org.in",
    "nddb.coop",
    "apeda.gov.in",
    "kheloindia.gov.in",
    "sportsauthorityofindia.nic.in",
    "padmaawards.gov.in",
    "sahitya-akademi.gov.in",
    "mospi.gov.in",
    "esankhyiki.mospi.gov.in",
    "esaharyana.gov.in",
)

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "over", "after", "under",
    "india", "indian", "haryana", "state", "government", "govt", "ministry", "union", "cabinet",
    "chief", "minister", "announces", "announced", "announcement", "launches", "launched",
    "approves", "approved", "updates", "update", "report", "reports", "plan", "plans", "new",
    "major", "landmark", "historic", "key", "2025", "2026", "2027", "scheme", "policy",
}

BLOCKED_REDIRECT_HOSTS = (
    "news.google.com", "google.com", "facebook.com", "instagram.com", "youtube.com",
    "youtu.be", "x.com", "twitter.com", "t.me", "whatsapp.com", "bit.ly", "tinyurl.com",
)

ERROR_PAGE_MARKERS = (
    "page not found", "404 not found", "site under maintenance",
    "under construction", "service unavailable", "access denied",
)

SPECIFICITY_PATTERNS = {
    "appointment": (
        "principal secretary", "प्रधान सचिव", "reshuffle", "फेरबदल",
        "narayanan", "नारायणन", "rakesh gupta", "राकेश गुप्ता",
        "appointed", "नियुक्त", "director general", "महानिदेशक", "chairman", "अध्यक्ष",
        "chairperson", "vice chancellor", "कुलपति", "president",
    ),
    "sports": (
        "olympic", "ओलंपिक", "paralympic", "पैराओलंपिक", "gold", "silver", "bronze",
        "स्वर्ण", "रजत", "कांस्य", "medal", "पदक", "championship", "grand slam",
        "commonwealth", "asian games", "world cup", "diamond league", "wrestling", "boxing",
        "shooting", "athletics", "badminton", "kabaddi",
    ),
    "award": (
        "award", "पुरस्कार", "padma", "पद्म", "nobel", "नोबेल", "akademi", "अकादमी",
        "bharat ratna", "भारत रत्न", "khel ratna", "खेल रत्न", "jnanpith", "ज्ञानपीठ",
        "saraswati samman", "सरस्वती सम्मान", "magasaysay", "मैग्सेसे", "oscar", "ऑस्कर",
    ),
    "scheme_bill": (
        "scheme", "योजना", "bill", "विधेयक", "act", "अधिनियम", "amendment", "संशोधन",
        "yojana", "mission", "मिशन", "portal", "पोर्टल", "chatbot", "चैटबॉट",
    ),
}

ONGOING_ROSTER_KEYWORDS = (
    "commonwealth", "asian games", "olympic", "paralympic", "world cup", "championship",
    "tournament", "khel mahakumbh", "medal tally", "medals", "reshuffle", "transfer",
    "posting", "postings", "padma", "budget",
    "राष्ट्रमंडल", "एशियाई खेल", "ओलंपिक", "पैराओलंपिक", "चैंपियनशिप", "पदक तालिका",
    "फेरबदल", "तबादल", "नियुक्ति", "बजट",
)

MAX_DETAILED_BULLETS = 4
MAX_WORDS_PER_EN_BULLET = 42
MAX_WORDS_PER_HI_BULLET = 45
MAX_TOTAL_EN_WORDS = 165
MAX_TOTAL_HI_WORDS = 185
MAX_ADDITIONAL_FACTS = 3

DEAD_OFFICIAL_HOSTS = (
    "dbtindia.gov.in",
    "main.sci.gov.in",
)

PLACEHOLDER_MARKERS = (
    "no eligible event",
    "no new event",
    "no press release",
    "requested time window",
    "no events found",
    "कोई योग्य घटना नहीं",
    "निर्धारित समय सीमा के लिए",
    "कोई नई घटना नहीं",
)

# Active models only (removed deprecated gemini-2.5-flash & gemini-2.5-flash-lite)
ACTIVE_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
]


def is_placeholder_record(record: dict) -> bool:
    blob = " ".join(
        str(record.get(k, ""))
        for k in ("title", "title_hi", "question", "question_hi", "answer", "answer_hi", "details", "details_hi")
    ).lower()
    return any(m in blob for m in PLACEHOLDER_MARKERS)


def has_dns_record(host: str) -> bool:
    clean_host = (host or "").strip().lower().split(":")[0]
    if not clean_host or clean_host in DEAD_OFFICIAL_HOSTS:
        return False
    try:
        socket.getaddrinfo(clean_host, 443, type=socket.SOCK_STREAM)
        return True
    except OSError:
        return False


_URL_VERIFY_CACHE: dict[str, str] = {}


def load_existing_json(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def make_dedupe_key(text: str) -> str:
    return re.sub(r"\W+", "", (text or "").lower())


def topic_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    return {w for w in words if w not in STOPWORDS}


def extract_numbers_set(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text or ""))


def extract_event_date_from_text(text: str):
    """Extract an explicit event date mentioned inside details text (e.g., '24 Dec 2026')."""
    if not text:
        return None
    m = re.search(
        r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d{2})\b",
        text,
        flags=re.IGNORECASE,
    )
    return parse_dd_mmm_yyyy(m.group(1)) if m else None


def resolve_effective_event_date(record: dict, fallback_date: str) -> str:
    """Prefer the actual event date over today's publish/run date."""
    for field in ("event_date", "date"):
        parsed = parse_dd_mmm_yyyy(record.get(field, ""))
        if parsed:
            return parsed.strftime("%d %b %Y")
    parsed_body = extract_event_date_from_text(
        f"{record.get('details', '')} {record.get('details_hi', '')}"
    )
    if parsed_body:
        return parsed_body.strftime("%d %b %Y")
    return fallback_date


def build_event_fingerprint(record: dict) -> str:
    """Create a stable fingerprint combining event date, top title tokens, and numeric values."""
    ev_date = resolve_effective_event_date(record, "")
    title = str(record.get("title") or record.get("question") or "")
    toks = sorted(topic_tokens(title))[:5]
    nums = sorted(extract_numbers_set(f"{title} {record.get('answer', '')}"))[:4]
    return f"{ev_date}|{'-'.join(toks)}|{'-'.join(nums)}"


def is_ongoing_roster_topic(record: dict) -> bool:
    blob = " ".join(
        str(record.get(k, ""))
        for k in ("title", "title_hi", "category", "details")
    ).lower()
    return any(k in blob for k in ONGOING_ROSTER_KEYWORDS)


def has_meaningful_new_addition(existing_item: dict, new_item: dict) -> bool:
    """Return True only when new_item contributes materially new facts/tokens/numbers."""
    ex_blob = " ".join([
        str(existing_item.get("title", "")),
        str(existing_item.get("question", "")),
        str(existing_item.get("answer", "")),
        str(existing_item.get("details", "")),
    ])
    nw_blob = " ".join([
        str(new_item.get("title", "")),
        str(new_item.get("question", "")),
        str(new_item.get("answer", "")),
        str(new_item.get("details", "")),
    ])
    ex_tokens = topic_tokens(ex_blob)
    nw_tokens = topic_tokens(nw_blob)
    if not nw_tokens:
        return False
    novel_tokens = nw_tokens - ex_tokens
    novel_nums = extract_numbers_set(nw_blob) - extract_numbers_set(ex_blob)
    return len(novel_tokens) >= 5 or len(novel_nums) >= 2


def is_duplicate_question(existing_notes: list[dict], candidate: dict) -> bool:
    cand_q = make_dedupe_key(candidate.get("question", ""))
    cand_tok = topic_tokens(f"{candidate.get('question', '')} {candidate.get('answer', '')}")
    for ex in existing_notes:
        ex_q = make_dedupe_key(ex.get("question", ""))
        if cand_q and ex_q and cand_q == ex_q:
            return True
        ex_tok = topic_tokens(f"{ex.get('question', '')} {ex.get('answer', '')}")
        if cand_tok and ex_tok:
            if (len(cand_tok & ex_tok) / max(1, len(cand_tok | ex_tok))) >= 0.55:
                return True
    return False


def build_previous_knowledge_digest(records: list[dict], limit: int = 75) -> str:
    """Compact digest of already-covered titles/questions with event dates for prompt-level dedupe."""
    lines = []
    for r in records[:limit]:
        ev = resolve_effective_event_date(r, "")
        label = str(r.get("title") or r.get("question") or "").strip()
        if label:
            lines.append(f"- [{ev}] {label}")
    return "\n".join(lines) if lines else "- None"


def is_candidate_same_topic(title_a: str, title_b: str, details_a: str = "", details_b: str = "") -> bool:
    ta = topic_tokens(title_a)
    tb = topic_tokens(title_b)
    if not ta or not tb:
        return False
    common = ta & tb
    smaller = min(len(ta), len(tb))
    if len(common) >= 2 and (len(common) / max(1, smaller)) >= 0.5:
        return True
    if len(common) >= 2:
        da = topic_tokens(f"{title_a} {details_a[:180]}")
        db = topic_tokens(f"{title_b} {details_b[:180]}")
        if len(da & db) >= 6:
            return True
    return False


def strip_official_line(details_text: str) -> str:
    text = (details_text or "").strip()
    text = re.split(r"\n•\s*(?:Official Website|आधिकारिक वेबसाइट)\s*:", text, maxsplit=1)[0].strip()
    return text


def strip_official_and_additional(details_text: str) -> str:
    text = strip_official_line(details_text)
    text = re.split(
        r"\n•\s*(?:Additional\s*Facts?|अतिरिक्त\s*तथ्य)\s*:",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip()
    return text


def is_incomplete_tile(tile: dict) -> bool:
    """Reject headline-only shells that lack actual body text in both EN and HI."""
    if is_placeholder_record(tile):
        return True
    body_en = re.sub(
        r"•\s*Event Date & Context:[^\n]*",
        "",
        strip_official_and_additional(tile.get("details", "")),
        flags=re.IGNORECASE,
    ).strip()
    body_hi = re.sub(
        r"•\s*घटना तिथि व संदर्भ:[^\n]*",
        "",
        strip_official_and_additional(tile.get("details_hi", "")),
        flags=re.IGNORECASE,
    ).strip()
    return len(body_en.split()) < 15 and len(body_hi.split()) < 15


def count_additional_fact_headers(details_text: str) -> int:
    return len(re.findall(r"•\s*(?:Additional\s*Facts?|अतिरिक्त\s*तथ्य)\s*:", details_text or "", flags=re.IGNORECASE))


def count_arrow_bullets(details_text: str) -> int:
    return len(re.findall(r"(?:^|\n)\s*➤", details_text or ""))


NO_CAP_KEYWORDS = (
    "medal", "medallist", "medalist", "gold", "silver", "bronze", "championship",
    "tournament", "commonwealth", "asian games", "olympic", "paralympic", "world cup",
    "karate", "wrestling", "boxing", "shooting", "athletics", "badminton", "squash",
    "kabaddi", "hockey", "archery", "weightlifting", "grand slam", "khel mahakumbh",
    "reshuffle", "transfer", "posting", "appointed", "appointment", "principal secretary",
    "additional chief secretary", "commissioner", "director", "ias", "hcs", "ips", "ifos",
    "padma", "award", "bharat ratna", "khel ratna", "arjuna", "budget",
    "पदक", "स्वर्ण", "रजत", "कांस्य", "चैंपियनशिप", "तबादल", "फेरबदल", "नियुक्त", "नियुक्ति",
    "पुरस्कार", "पद्म", "बजट",
)


def is_no_cap_tile(tile: dict) -> bool:
    """Detect high-importance tiles (medals, postings/reshuffles, awards, budgets) with NO word/bullet cap."""
    if tile.get("no_word_cap") or tile.get("is_long_form") or tile.get("is_haryana_roster"):
        return True
    blob = " ".join([
        str(tile.get("title", "")),
        str(tile.get("title_hi", "")),
        str(tile.get("category", "")),
        str(tile.get("details", "")),
    ]).lower()
    return any(k in blob for k in NO_CAP_KEYWORDS)


def fetch_article_text(url: str, timeout: int = 8, max_chars: int = 5000) -> str:
    """Fetch readable body text from an article URL so rosters/tables aren't lost to 260-char RSS snippets."""
    norm = normalize_url(url)
    if not norm:
        return ""
    try:
        resp = requests.get(norm, headers=HEADERS, timeout=timeout, allow_redirects=True)
        if resp.status_code >= 400:
            return ""
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "noscript"]):
            tag.decompose()
        text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
        return text[:max_chars]
    except Exception:
        return ""


def is_tile_oversized_or_dirty(tile: dict) -> bool:
    # NEVER truncate or shrink high-importance roster tiles (medals, postings, awards, budgets)
    if is_no_cap_tile(tile):
        return False
    det_en = tile.get("details", "") or ""
    det_hi = tile.get("details_hi", "") or ""

    if count_additional_fact_headers(det_en) > 1 or count_additional_fact_headers(det_hi) > 1:
        return True
    if count_arrow_bullets(det_en) > MAX_ADDITIONAL_FACTS or count_arrow_bullets(det_hi) > MAX_ADDITIONAL_FACTS:
        return True
    if len(tile.get("additional_facts") or []) > MAX_ADDITIONAL_FACTS:
        return True
    if len(tile.get("additional_facts_hi") or []) > MAX_ADDITIONAL_FACTS:
        return True

    body_en = strip_official_and_additional(det_en)
    body_hi = strip_official_and_additional(det_hi)

    en_bullets = [ln.strip() for ln in body_en.splitlines() if ln.strip().startswith("•")]
    hi_bullets = [ln.strip() for ln in body_hi.splitlines() if ln.strip().startswith("•")]

    if len(en_bullets) > MAX_DETAILED_BULLETS or len(hi_bullets) > MAX_DETAILED_BULLETS:
        return True
    if any(len(b.split()) > MAX_WORDS_PER_EN_BULLET for b in en_bullets):
        return True
    if any(len(b.split()) > MAX_WORDS_PER_HI_BULLET for b in hi_bullets):
        return True
    if len(body_en.split()) > MAX_TOTAL_EN_WORDS or len(body_hi.split()) > MAX_TOTAL_HI_WORDS:
        return True

    return False


def enforce_detailed_tile_cap(details_text: str, max_bullets: int = 4, max_words_per_bullet: int = 42) -> str:
    cleaned = strip_official_and_additional(details_text)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    out = []
    for ln in lines:
        if ln.startswith("•"):
            words = ln.split()
            if len(words) > max_words_per_bullet:
                ln = " ".join(words[:max_words_per_bullet]).rstrip(".,;:") + "."
            out.append(ln)
            if len(out) >= max_bullets:
                break
        elif not out:
            out.append(ln)
    return "\n".join(out)


def parse_ist_timestamp(ts_value) -> datetime | None:
    if not ts_value or not isinstance(ts_value, str):
        return None
    s = ts_value.strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s)
        return dt.astimezone(IST) if dt.tzinfo else dt.replace(tzinfo=IST)
    except ValueError:
        pass
    cleaned = re.sub(r"\s+IST$", "", s, flags=re.IGNORECASE).strip()
    for fmt in ("%d %b %Y, %I:%M %p", "%d %B %Y, %I:%M %p", "%d %b %Y %H:%M:%S", "%d %b %Y"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def compute_incremental_since_dt(prev_data: dict, now_ist: datetime) -> tuple[datetime | None, int, bool]:
    force_backfill = os.environ.get("FORCE_BACKFILL_WINDOW", "").strip().lower() in ("1", "true", "yes")
    if force_backfill:
        return None, 168, True

    anchor = (
        parse_ist_timestamp(prev_data.get("last_successful_run_ist"))
        or parse_ist_timestamp(prev_data.get("last_updated_ist"))
    )
    has_existing_items = bool(
        prev_data.get("items") or prev_data.get("short_notes") or prev_data.get("long_form_items")
    )
    if not anchor or not has_existing_items:
        return None, 0, True

    if anchor > now_ist:
        anchor = now_ist - timedelta(hours=6)

    elapsed = now_ist - anchor
    if elapsed >= timedelta(hours=11, minutes=30):
        return max(anchor, now_ist - timedelta(hours=12)), 12, False
    return anchor, 6, False


def rss_entry_in_since_dt(entry, since_dt: datetime, now_ist: datetime) -> bool:
    pub_struct = entry.get("published_parsed") or entry.get("updated_parsed")
    if pub_struct:
        try:
            pub_dt = datetime(*pub_struct[:6], tzinfo=timezone.utc).astimezone(IST)
            return since_dt <= pub_dt <= now_ist
        except Exception:
            pass
    pub_raw = (entry.get("published") or entry.get("updated") or "").strip()
    if pub_raw:
        try:
            pub_dt = parsedate_to_datetime(pub_raw).astimezone(IST)
            return since_dt <= pub_dt <= now_ist
        except Exception:
            pass
    return False


def normalize_url(raw_url: str) -> str:
    if not raw_url or not isinstance(raw_url, str):
        return ""
    u = raw_url.strip().strip("<>\"'").rstrip(".,;:")
    if not u:
        return ""
    if u.startswith("//"):
        u = "https:" + u
    elif not u.startswith(("http://", "https://")):
        if re.match(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/.*)?$", u, flags=re.IGNORECASE):
            u = "https://" + u
        else:
            return ""
    return u


def format_display_site(url_or_host: str) -> str:
    raw = (url_or_host or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlparse(raw if "://" in raw else f"https://{raw}")
        host = (parsed.netloc or raw).lower().split(":")[0].strip("/")
        if host and not host.startswith("www.") and host.count(".") >= 1:
            return f"www.{host}"
        return host
    except Exception:
        return raw


def is_official_url(url: str) -> bool:
    u = normalize_url(url)
    if not u:
        return False
    try:
        parsed = urllib.parse.urlparse(u)
        host = (parsed.netloc or "").lower().split(":")[0]
        if not host or any(b in host for b in BLOCKED_REDIRECT_HOSTS) or host in DEAD_OFFICIAL_HOSTS:
            return False
        return any(host == d.lstrip(".") or host.endswith(d) for d in OFFICIAL_DOMAINS)
    except Exception:
        return False


def get_domain_label(url: str) -> str:
    try:
        host = (urllib.parse.urlparse(normalize_url(url)).netloc or "").lower().split(":")[0]
        return host.removeprefix("www.") or "india.gov.in"
    except Exception:
        return "india.gov.in"


def resolve_working_official_url(
    url: str, timeout: int = 6, retries: int = 1, allow_403_waf: bool = False
) -> str:
    norm = normalize_url(url)
    if not is_official_url(norm):
        return ""
    host = (urllib.parse.urlparse(norm).netloc or "").lower().split(":")[0]
    if not has_dns_record(host):
        return ""
    cache_key = f"{norm}|waf={int(allow_403_waf)}"
    if cache_key in _URL_VERIFY_CACHE:
        return _URL_VERIFY_CACHE[cache_key]

    candidates = [norm]
    if norm.startswith("https://"):
        candidates.append("http://" + norm[len("https://"):])

    for probe_url in candidates:
        for attempt in range(retries + 1):
            try:
                resp = requests.get(
                    probe_url, headers=HEADERS, timeout=timeout, allow_redirects=True, stream=True
                )
                final_url = normalize_url(resp.url or probe_url)
                status = resp.status_code
                snippet = ""
                if status < 400:
                    raw_bytes = resp.raw.read(4096, decode_content=True) or b""
                    snippet = raw_bytes.decode("utf-8", errors="ignore").lower()
                resp.close()

                if not is_official_url(final_url):
                    break
                if status == 403 and allow_403_waf:
                    _URL_VERIFY_CACHE[cache_key] = final_url
                    return final_url
                if status >= 400:
                    if status in (403, 429, 500, 502, 503, 504) and attempt < retries:
                        time.sleep(0.6 * (attempt + 1))
                        continue
                    break
                if len(snippet.strip()) < 200 and any(m in snippet for m in ERROR_PAGE_MARKERS):
                    break
                _URL_VERIFY_CACHE[cache_key] = final_url
                return final_url
            except requests.RequestException:
                if attempt < retries:
                    time.sleep(0.6 * (attempt + 1))
                    continue

    _URL_VERIFY_CACHE[cache_key] = ""
    return ""


def fallback_official_portals(item: dict, max_links: int = 3) -> list[str]:
    text = " ".join([
        str(item.get("title", "")), str(item.get("question", "")),
        str(item.get("answer", "")), str(item.get("category", "")),
        str(item.get("details", "")), str(item.get("region", "")),
    ]).lower()

    portals: list[str] = []

    def add(u: str):
        if u and u not in portals:
            portals.append(u)

    if "pib" in text or item.get("is_pib"):
        add("https://pib.gov.in/")
    if "agristack" in text or "kisan pehchan" in text or "bharat vistaar" in text:
        add("https://agriwelfare.gov.in/")
    if any(k in text for k in ["khelo india", "youth affairs", "sports", "olympic", "paralympic", "wrestling", "commonwealth", "world cup", "grand slam", "cricket", "hockey", "shooting", "boxing", "ipl"]):
        add("https://yas.gov.in/")
        add("https://kheloindia.gov.in/")
    if any(k in text for k in ["biopharma", "biotechnology", "dbt", "semicon", "semiconductor", "ai ", "artificial intelligence", "quantum", "supercomputer"]):
        add("https://www.meity.gov.in/")
        add("https://dst.gov.in/")
    if any(k in text for k in ["isro", "gaganyaan", "satellite", "space", "chandrayaan", "navic", "pslv", "lvm"]):
        add("https://www.isro.gov.in/")
    if any(k in text for k in ["drdo", "missile", "defence", "coast guard", "army", "navy", "air force", "hal", "brahmos"]):
        add("https://mod.gov.in/")
        add("https://www.drdo.gov.in/")
    if any(k in text for k in ["ramsar", "tiger reserve", "wildlife", "forest", "biodiversity", "wetland", "aravalli", "climate", "environment", "iucn", "landfill", "air quality"]):
        add("https://moef.gov.in/")
    if any(k in text for k in ["high court", "supreme court", "court", "judiciary", "tribunal", "ngt"]):
        if "ngt" in text or "green tribunal" in text:
            add("https://greentribunal.gov.in/")
        if "supreme court" in text:
            add("https://www.sci.gov.in/")
        if "haryana" in text or "punjab" in text or "chandigarh" in text:
            add("https://highcourtchd.gov.in/")
    if any(k in text for k in ["vidhan sabha", "legislative assembly", "chief secretary", "principal secretary", "reshuffle", "anurag rastogi", "rakesh gupta", "narayanan"]):
        add("https://csharyana.gov.in/")
        add("https://haryanaassembly.gov.in/")
    if any(k in text for k in ["hssc", "hpsc", "hbse", "haryana", "nayab", "kurukshetra", "hisar", "gurugram", "hansi", "jind", "panchkula", "faridabad", "rohtak", "sonipat", "karnal", "ambala", "sirsa"]):
        add("https://haryana.gov.in/")
        add("https://prharyana.gov.in/")
    if any(k in text for k in ["agriculture", "farmer", "crop", "msp", "kisan", "sugarcane", "horticulture", "dairy", "fisheries"]):
        add("https://agriwelfare.gov.in/")
        add("https://icar.org.in/")
    if any(k in text for k in ["health", "hospital", "medical", "ayushman", "aiims", "icmr", "nmc"]):
        add("https://mohfw.gov.in/")
        add("https://www.icmr.gov.in/")
    if any(k in text for k in ["education", "school", "university", "student", "scholarship", "nta"]):
        add("https://www.education.gov.in/")
    if any(k in text for k in ["fta", "trade", "export", "msme", "startup", "industry", "gi tag", "commerce"]):
        add("https://commerce.gov.in/")
    if any(k in text for k in ["budget", "tax", "finance commission", "gst", "fiscal"]):
        add("https://www.indiabudget.gov.in/")
        add("https://mof.gov.in/")
    if any(k in text for k in ["rbi", "repo", "monetary policy", "banking", "liquidity", "inflation"]):
        add("https://www.rbi.org.in/")
    if any(k in text for k in ["mospi", "cpi", "iip", "gdp", "gsdp", "statistics"]):
        add("https://www.mospi.gov.in/")
        add("https://esankhyiki.mospi.gov.in/")
    if any(k in text for k in ["niti aayog", "index", "ranking"]):
        add("https://www.niti.gov.in/")
    if any(k in text for k in ["act", "amendment", "bill", "constitution", "parliament"]):
        add("https://www.indiacode.nic.in/")

    add("https://pib.gov.in/")
    add("https://www.india.gov.in/")
    return portals[:max_links]


def search_official_urls_via_rss(query_text: str, max_links: int = 3) -> list[str]:
    cleaned = re.sub(r"[^\w\s-]", " ", query_text or "").strip()
    short_q = " ".join(cleaned.split()[:8])
    if not short_q:
        return []
    found_urls: list[str] = []
    seen_domains: set[str] = set()
    for dom in ("pib.gov.in", "gov.in", "nic.in"):
        try:
            q = urllib.parse.quote(f"{short_q} site:{dom}")
            rss_url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
            feed = feedparser.parse(rss_url)
            for entry in feed.entries[:3]:
                raw_links = [(entry.get("link") or "").strip()]
                soup = BeautifulSoup(entry.get("summary", ""), "html.parser")
                raw_links.extend(a["href"].strip() for a in soup.find_all("a", href=True))
                for raw in raw_links:
                    working = resolve_working_official_url(raw)
                    if working:
                        d_label = get_domain_label(working)
                        if d_label not in seen_domains:
                            seen_domains.add(d_label)
                            found_urls.append(working)
                            if len(found_urls) >= max_links:
                                return found_urls
        except Exception:
            continue
    return found_urls


def collect_additional_verification_index(
    since_dt: datetime | None = None, now_ist: datetime | None = None
) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for source_name, feed_url in ADDITIONAL_VERIFICATION_RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
        except Exception:
            continue
        for entry in feed.entries[:30]:
            if since_dt is not None and now_ist is not None:
                if not rss_entry_in_since_dt(entry, since_dt, now_ist):
                    continue
            title = (entry.get("title") or "").strip()
            summary = BeautifulSoup(entry.get("summary") or entry.get("description") or "", "html.parser").get_text(" ", strip=True)
            tokens = topic_tokens(f"{title} {summary[:160]}")
            for tok in tokens:
                bucket = index.setdefault(tok, [])
                if source_name not in bucket:
                    bucket.append(source_name)
    return index


def cross_verify_item_across_sources(
    item: dict, verification_index: dict[str, list[str]]
) -> dict:
    updated = dict(item)
    text_for_match = " ".join([
        str(updated.get("title", "")),
        str(updated.get("question", "")),
        str(updated.get("answer", "")),
        str(updated.get("details", ""))[:240],
    ])
    tokens = topic_tokens(text_for_match)
    source_hits: dict[str, int] = {}
    for tok in tokens:
        for src in verification_index.get(tok, []):
            source_hits[src] = source_hits.get(src, 0) + 1

    corroborating = [
        src for src, hits in sorted(source_hits.items(), key=lambda x: (-x[1], x[0]))
        if hits >= 2
    ][:4]
    updated["verified_sources"] = corroborating
    updated["source_verification_count"] = len(corroborating)
    updated["cross_verified"] = len(corroborating) >= 2
    return updated


def append_official_websites_to_details(
    details_text: str, urls: list[str], heading_label: str, max_links: int = 3
) -> str:
    base = strip_official_line(details_text)
    if not urls:
        return base
    clean_urls = [u for u in (normalize_url(x) for x in urls[:max_links]) if u]
    if not clean_urls:
        return base
    line = f"• {heading_label}: {', '.join(clean_urls)}"
    return f"{base}\n{line}" if base else line


def resolve_official_urls_for_item(
    item: dict, candidate_urls: list[str] | None = None,
    search_if_missing: bool = False, max_links: int = 3,
) -> tuple[list[str], bool]:
    pool: list[str] = []
    if isinstance(candidate_urls, list):
        pool.extend(candidate_urls)
    for key in ("official_source_url", "official_url", "source_url"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            pool.append(val.strip())

    chosen_urls: list[str] = []
    seen_domains: set[str] = set()
    direct_verified = False

    for cand in pool:
        working = resolve_working_official_url(cand, allow_403_waf=True)
        if working:
            dom = get_domain_label(working)
            if dom not in seen_domains:
                seen_domains.add(dom)
                chosen_urls.append(working)
                direct_verified = True
                if len(chosen_urls) >= max_links:
                    break

    if len(chosen_urls) < min(2, max_links) and search_if_missing:
        title_str = str(item.get("title") or item.get("question") or "").strip()
        cat_str = str(item.get("category", "")).strip()
        for rss_u in search_official_urls_via_rss(f"{title_str} {cat_str}", max_links=max_links):
            dom = get_domain_label(rss_u)
            if dom not in seen_domains:
                seen_domains.add(dom)
                chosen_urls.append(rss_u)
                if len(chosen_urls) >= max_links:
                    break

    for fb in fallback_official_portals(item, max_links=max_links):
        if len(chosen_urls) >= max_links:
            break
        dom = get_domain_label(fb)
        if dom not in seen_domains:
            working_fb = resolve_working_official_url(fb, allow_403_waf=True)
            if working_fb:
                seen_domains.add(dom)
                chosen_urls.append(working_fb)

    return chosen_urls[:max_links], direct_verified


def attach_official_source_fields(
    item: dict, candidate_urls: list[str] | None = None,
    search_if_missing: bool = False, max_links: int = 3,
) -> dict:
    updated = dict(item)
    chosen_urls, direct_verified = resolve_official_urls_for_item(
        updated, candidate_urls=candidate_urls, search_if_missing=search_if_missing, max_links=max_links
    )
    primary_url = chosen_urls[0] if chosen_urls else "https://www.india.gov.in/"
    primary_domain = get_domain_label(primary_url)
    domains_list = [get_domain_label(u) for u in chosen_urls]
    link_objects = [
        {"domain": get_domain_label(u), "label": format_display_site(u), "url": u}
        for u in chosen_urls
    ]

    updated["official_source_url"] = primary_url
    updated["official_source_domain"] = primary_domain
    updated["official_source_urls"] = chosen_urls
    updated["official_source_domains"] = domains_list
    updated["official_source_links"] = link_objects
    updated["official_source_verified"] = True
    updated["official_source_mode"] = "verified_direct" if direct_verified else "verified_portal_set"
    updated["official_source_label"] = f"Official Website: {', '.join(chosen_urls)}"
    updated["official_source_label_hi"] = f"आधिकारिक वेबसाइट: {', '.join(chosen_urls)}"
    updated["details"] = append_official_websites_to_details(
        updated.get("details", ""), chosen_urls, "Official Website", max_links=max_links
    )
    updated["details_hi"] = append_official_websites_to_details(
        updated.get("details_hi", ""), chosen_urls, "आधिकारिक वेबसाइट", max_links=max_links
    )
    return updated


def get_direct_newspaper_rss(
    max_per_feed: int = 35, since_dt: datetime | None = None, now_ist: datetime | None = None
) -> tuple[str, dict[str, list[str]], int]:
    seen_titles = set()
    items = []
    discovered_official_urls: dict[str, list[str]] = {}

    for source_name, feed_url in DIRECT_NEWS_RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
        except Exception:
            continue
        for entry in feed.entries[:max_per_feed]:
            if since_dt is not None and now_ist is not None:
                if not rss_entry_in_since_dt(entry, since_dt, now_ist):
                    continue
            raw_title = (entry.get("title") or "").strip()
            clean_key = raw_title.rsplit(" - ", 1)[0].lower().strip()
            if raw_title and clean_key not in seen_titles:
                seen_titles.add(clean_key)
                pub_date = (entry.get("published") or entry.get("updated") or "").strip()
                raw_summary = entry.get("summary") or entry.get("description") or ""
                summary = BeautifulSoup(raw_summary, "html.parser").get_text(" ", strip=True)[:260]
                items.append(f"- [{source_name} | {pub_date}] {raw_title} | Context: {summary}")

                entry_link = (entry.get("link") or "").strip()
                if is_official_url(entry_link):
                    discovered_official_urls.setdefault(clean_key, []).append(normalize_url(entry_link))

    return ("\n".join(items) if items else ""), discovered_official_urls, len(items)


def get_combined_rss(
    queries: list[str], window_days: int = 8, max_per_query: int = 95,
    since_dt: datetime | None = None, now_ist: datetime | None = None,
) -> tuple[str, dict[str, list[str]], int]:
    seen_titles = set()
    items = []
    discovered_official_urls: dict[str, list[str]] = {}
    effective_days = 1 if since_dt is not None else window_days

    for q in queries:
        encoded_q = urllib.parse.quote(f"{q} when:{effective_days}d")
        url = f"https://news.google.com/rss/search?q={encoded_q}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            feed = feedparser.parse(url)
        except Exception:
            continue
        for entry in feed.entries[:max_per_query]:
            if since_dt is not None and now_ist is not None:
                if not rss_entry_in_since_dt(entry, since_dt, now_ist):
                    continue
            raw_title = (entry.get("title") or "").strip()
            clean_key = raw_title.rsplit(" - ", 1)[0].lower().strip()
            if raw_title and clean_key not in seen_titles:
                seen_titles.add(clean_key)
                pub_date = (entry.get("published") or "").strip()
                raw_summary = entry.get("summary") or ""
                summary = BeautifulSoup(raw_summary, "html.parser").get_text(" ", strip=True)[:280]
                items.append(f"- [{pub_date}] {raw_title} | Context: {summary}")

                links_found = []
                entry_link = (entry.get("link") or "").strip()
                if is_official_url(entry_link):
                    links_found.append(normalize_url(entry_link))
                soup = BeautifulSoup(raw_summary, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = normalize_url(a["href"].strip())
                    if is_official_url(href) and href not in links_found:
                        links_found.append(href)
                if links_found:
                    discovered_official_urls[clean_key] = links_found

    return ("\n".join(items) if items else ""), discovered_official_urls, len(items)


def match_candidate_official_urls(title: str, discovered_map: dict[str, list[str]]) -> list[str]:
    t_tokens = topic_tokens(title)
    if not t_tokens:
        return []
    matched = []
    for k, urls in discovered_map.items():
        if len(t_tokens & topic_tokens(k)) >= 2:
            for u in urls:
                if u not in matched:
                    matched.append(u)
    return matched[:6]


def parse_dd_mmm_yyyy(date_text: str):
    if not date_text or str(date_text).strip().lower() in ("not specified", "n/a", "none", ""):
        return None
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(date_text).strip(), fmt).date()
        except ValueError:
            continue
    return None


def is_within_window(item_date_str: str, start_dt, end_dt) -> bool:
    parsed = parse_dd_mmm_yyyy(item_date_str)
    if not parsed:
        return True
    return start_dt <= parsed <= end_dt


def sort_latest_first(records: list[dict], fallback_date) -> list[dict]:
    return sorted(
        records,
        key=lambda r: (
            parse_dd_mmm_yyyy(r.get("event_date") or r.get("date", "")) or fallback_date,
            1 if r.get("_is_new_or_updated") or r.get("merged_updated") else 0,
        ),
        reverse=True,
    )


def normalize_additional_facts(raw_facts, max_facts: int = MAX_ADDITIONAL_FACTS) -> list[str]:
    if not isinstance(raw_facts, list):
        return []
    cleaned = []
    seen = set()
    for fact in raw_facts:
        text = str(fact).strip()
        if not text:
            continue
        text = re.sub(
            r"^(?:[•➤\s]+)?(?:Additional\s*(?:Facts?|Points?)|अतिरिक्त\s*(?:तथ्य|बिंदु))\s*:?\s*",
            "", text, flags=re.IGNORECASE,
        ).strip()
        text = re.sub(r"^[•➤\-\*]+\s*", "", text).strip()
        key = make_dedupe_key(text)
        if text and key not in seen:
            seen.add(key)
            cleaned.append(text)
        if len(cleaned) >= max_facts:
            break
    return cleaned


def filter_non_repeating_facts(details_text: str, facts_list: list[str], overlap_threshold: float = 0.55) -> list[str]:
    """Drop any additional fact that merely paraphrases/repeats text already in the main bullets."""
    base_body = strip_official_and_additional(details_text)
    base_tokens = topic_tokens(base_body)
    base_nums = set(re.findall(r"\d+(?:[.,]\d+)?", base_body))

    kept = []
    for fact in facts_list:
        f_tokens = topic_tokens(fact)
        f_nums = set(re.findall(r"\d+(?:[.,]\d+)?", fact))
        if not f_tokens:
            continue
        overlap_ratio = len(f_tokens & base_tokens) / max(1, len(f_tokens))
        has_new_number = bool(f_nums - base_nums)
        if overlap_ratio >= overlap_threshold and not has_new_number:
            continue
        kept.append(fact)
    return kept


def append_additional_facts_to_details(
    details_text: str, facts_list: list[str], heading_label: str, max_facts: int = MAX_ADDITIONAL_FACTS
) -> str:
    base = strip_official_and_additional(details_text)
    trimmed = (facts_list or [])[:max_facts]
    if not trimmed:
        return base
    lines = [f"• {heading_label}:"] + [f"➤ {fact}" for fact in trimmed]
    block = "\n".join(lines)
    return f"{base}\n{block}" if base else block


def normalize_oversized_existing_tiles(tiles: list[dict], call_gemini_fn, max_links: int = 3) -> list[dict]:
    result = []
    for tile in tiles:
        if not is_tile_oversized_or_dirty(tile):
            result.append(tile)
            continue

        body_en = strip_official_and_additional(tile.get("details", ""))
        body_hi = strip_official_and_additional(tile.get("details_hi", ""))
        existing_facts_en = normalize_additional_facts(tile.get("additional_facts", []), max_facts=MAX_ADDITIONAL_FACTS)
        existing_facts_hi = normalize_additional_facts(tile.get("additional_facts_hi", []), max_facts=MAX_ADDITIONAL_FACTS)

        only_facts_dirty = (
            len(body_en.split()) <= MAX_TOTAL_EN_WORDS
            and len(body_hi.split()) <= MAX_TOTAL_HI_WORDS
            and all(len(ln.split()) <= MAX_WORDS_PER_EN_BULLET for ln in body_en.splitlines() if ln.strip().startswith("•"))
            and all(len(ln.split()) <= MAX_WORDS_PER_HI_BULLET for ln in body_hi.splitlines() if ln.strip().startswith("•"))
        )
        if only_facts_dirty:
            t_copy = dict(tile)
            t_copy["additional_facts"] = filter_non_repeating_facts(body_en, existing_facts_en)[:MAX_ADDITIONAL_FACTS]
            t_copy["additional_facts_hi"] = filter_non_repeating_facts(body_hi, existing_facts_hi)[:MAX_ADDITIONAL_FACTS]
            t_copy["details"] = append_additional_facts_to_details(body_en, t_copy["additional_facts"], "Additional Facts", MAX_ADDITIONAL_FACTS)
            t_copy["details_hi"] = append_additional_facts_to_details(body_hi, t_copy["additional_facts_hi"], "अतिरिक्त तथ्य", MAX_ADDITIONAL_FACTS)
            result.append(attach_official_source_fields(t_copy, candidate_urls=t_copy.get("official_source_urls"), search_if_missing=False, max_links=max_links))
            continue

        resize_prompt = f"""
Condense this oversized Detailed Current Affairs tile so it matches the size of a normal standard Detailed tile.
Keep the exact 4-bullet structure in EN and HI:
EN: • Event Date & Context: <DD MMM YYYY or date range> — ... / • Major Highlights & Figures: ... / • Significance / Impact: ... / • Exam Point: ...
HI: • घटना तिथि व संदर्भ: <DD MMM YYYY या अवधि> — ... / • प्रमुख तथ्य व आँकड़े: ... / • महत्व व प्रभाव: ... / • परीक्षा बिंदु: ...

STRICT RULES:
- ~110–145 words total across all 4 bullets (max ~35–40 words per bullet).
- Return AT MOST 3 major, brand-new items in 'additional_facts' and 'additional_facts_hi' that do NOT repeat facts already in 'details' or 'details_hi'.
- Do NOT include '• Additional Facts:' / '• अतिरिक्त तथ्य:' or '• Official Website:' / '• आधिकारिक वेबसाइट:' inside 'details' or 'details_hi'.

TILE:
{json.dumps({"title": tile.get("title", ""), "title_hi": tile.get("title_hi", ""), "details": body_en, "details_hi": body_hi, "additional_facts": existing_facts_en, "additional_facts_hi": existing_facts_hi}, ensure_ascii=False)}

Return ONLY a valid JSON array with 1 object:
[
  {{
    "title": "...",
    "title_hi": "...",
    "details": "...",
    "details_hi": "...",
    "additional_facts": ["..."],
    "additional_facts_hi": ["..."]
  }}
]
"""
        res = call_gemini_fn(resize_prompt) or []
        t_copy = dict(tile)
        if res and isinstance(res[0], dict):
            r = res[0]
            det_en = enforce_detailed_tile_cap(str(r.get("details", body_en)).strip(), MAX_DETAILED_BULLETS, MAX_WORDS_PER_EN_BULLET)
            det_hi = enforce_detailed_tile_cap(str(r.get("details_hi", body_hi)).strip(), MAX_DETAILED_BULLETS, MAX_WORDS_PER_HI_BULLET)
            add_en = filter_non_repeating_facts(det_en, normalize_additional_facts(r.get("additional_facts") or existing_facts_en, max_facts=MAX_ADDITIONAL_FACTS))[:MAX_ADDITIONAL_FACTS]
            add_hi = filter_non_repeating_facts(det_hi, normalize_additional_facts(r.get("additional_facts_hi") or existing_facts_hi, max_facts=MAX_ADDITIONAL_FACTS))[:MAX_ADDITIONAL_FACTS]
            t_copy["title"] = str(r.get("title", t_copy.get("title", ""))).strip()
            t_copy["title_hi"] = str(r.get("title_hi", t_copy.get("title_hi", ""))).strip()
            t_copy["lang_hi"] = t_copy["title_hi"]
            t_copy["additional_facts"] = add_en
            t_copy["additional_facts_hi"] = add_hi
            t_copy["details"] = append_additional_facts_to_details(det_en, add_en, "Additional Facts", MAX_ADDITIONAL_FACTS)
            t_copy["details_hi"] = append_additional_facts_to_details(det_hi, add_hi, "अतिरिक्त तथ्य", MAX_ADDITIONAL_FACTS)
        else:
            det_en = enforce_detailed_tile_cap(body_en, MAX_DETAILED_BULLETS, MAX_WORDS_PER_EN_BULLET)
            det_hi = enforce_detailed_tile_cap(body_hi, MAX_DETAILED_BULLETS, MAX_WORDS_PER_HI_BULLET)
            t_copy["additional_facts"] = filter_non_repeating_facts(det_en, existing_facts_en)[:MAX_ADDITIONAL_FACTS]
            t_copy["additional_facts_hi"] = filter_non_repeating_facts(det_hi, existing_facts_hi)[:MAX_ADDITIONAL_FACTS]
            t_copy["details"] = append_additional_facts_to_details(det_en, t_copy["additional_facts"], "Additional Facts", MAX_ADDITIONAL_FACTS)
            t_copy["details_hi"] = append_additional_facts_to_details(det_hi, t_copy["additional_facts_hi"], "अतिरिक्त तथ्य", MAX_ADDITIONAL_FACTS)

        result.append(attach_official_source_fields(t_copy, candidate_urls=t_copy.get("official_source_urls"), search_if_missing=False, max_links=max_links))
    return result


def merge_same_topic_tiles(
    existing_tiles: list[dict],
    new_tiles: list[dict],
    today_str: str,
    call_gemini_fn,
    max_links: int = 3,
    is_long_form: bool = False,
) -> list[dict]:
    working_existing = [dict(t) for t in existing_tiles if not is_incomplete_tile(t)]
    untouched_new: list[dict] = []

    for new_t in new_tiles:
        if is_incomplete_tile(new_t):
            continue
        match_idx = -1
        new_fp = build_event_fingerprint(new_t)
        for idx, ex_t in enumerate(working_existing):
            if ex_t.get("region") != new_t.get("region") and not is_ongoing_roster_topic(ex_t):
                continue
            if build_event_fingerprint(ex_t) == new_fp and new_fp.split("|")[0]:
                match_idx = idx
                break
            if is_candidate_same_topic(
                ex_t.get("title", ""), new_t.get("title", ""),
                ex_t.get("details", ""), new_t.get("details", ""),
            ):
                match_idx = idx
                break

        if match_idx == -1:
            ev_dt = resolve_effective_event_date(new_t, today_str)
            new_t["event_date"] = ev_dt
            new_t["date"] = ev_dt
            untouched_new.append(new_t)
            continue

        prev_t = working_existing[match_idx]
        # Prevent re-posting or re-churning unchanged events/matches
        if not has_meaningful_new_addition(prev_t, new_t):
            continue

        preserved_event_date = resolve_effective_event_date(prev_t, resolve_effective_event_date(new_t, today_str))

        # Ongoing tournaments/rosters: preserve all previous winners/officers and append only new additions
        if is_ongoing_roster_topic(prev_t) or is_ongoing_roster_topic(new_t):
            prev_en = strip_official_line(prev_t.get("details", ""))
            prev_hi = strip_official_line(prev_t.get("details_hi", ""))
            new_en = strip_official_and_additional(new_t.get("details", ""))
            new_hi = strip_official_and_additional(new_t.get("details_hi", ""))
            merged_tile = dict(prev_t)
            merged_tile.update({
                "date": preserved_event_date,
                "event_date": preserved_event_date,
                "details": f"{prev_en}\n• New Addition ({today_str}): {new_en}",
                "details_hi": f"{prev_hi}\n• नया जुड़ा विवरण ({today_str}): {new_hi}",
                "merged_updated": True,
                "_is_new_or_updated": True,
            })
            combined_urls = list(dict.fromkeys(
                (prev_t.get("official_source_urls") or []) + (new_t.get("official_source_urls") or [])
            ))
            working_existing[match_idx] = attach_official_source_fields(
                merged_tile, candidate_urls=combined_urls, search_if_missing=False, max_links=max_links
            )
            continue

        length_rule = (
            "Write an exhaustive, multi-category Long Form note with NO upper word limit."
            if is_long_form
            else (
                "Keep the exact 4-bullet Standard Notes structure ('• Event Date & Context:', "
                "'• Major Highlights & Figures:', '• Significance / Impact:', '• Exam Point:') in EN and HI. "
                "STRICT SIZE LIMIT: Rewrite and condense concisely so the ENTIRE merged tile is roughly the SAME length "
                "as ONE normal detailed tile (~110–145 words total across all 4 bullets; max ~35–40 words per bullet). "
                "Return AT MOST 3 major, brand-new items in 'additional_facts' and 'additional_facts_hi' that do NOT repeat facts already in 'details' or 'details_hi'. "
                "NEVER include '• Additional Facts:' / '• अतिरिक्त तथ्य:' or '• Official Website:' / '• आधिकारिक वेबसाइट:' inside 'details' or 'details_hi'."
            )
        )
        merge_prompt = f"""
You are merging two Current Affairs tiles about the SAME topic into ONE unified, non-repetitive tile.
Combine ALL unique facts, figures, dates, exact departments/vibhags, post/designation names, cadres/batches, sports events/medals, provisions, and exam points from BOTH tiles without repeating overlapping sentences.
{length_rule}

PREVIOUS TILE:
{json.dumps({"title": prev_t.get("title", ""), "title_hi": prev_t.get("title_hi", ""), "details": strip_official_and_additional(prev_t.get("details", "")), "details_hi": strip_official_and_additional(prev_t.get("details_hi", "")), "additional_facts": (prev_t.get("additional_facts") or [])[:3], "additional_facts_hi": (prev_t.get("additional_facts_hi") or [])[:3]}, ensure_ascii=False)}

NEW TILE:
{json.dumps({"title": new_t.get("title", ""), "title_hi": new_t.get("title_hi", ""), "details": strip_official_and_additional(new_t.get("details", "")), "details_hi": strip_official_and_additional(new_t.get("details_hi", "")), "additional_facts": (new_t.get("additional_facts") or [])[:3], "additional_facts_hi": (new_t.get("additional_facts_hi") or [])[:3]}, ensure_ascii=False)}

Return ONLY a valid JSON array with 1 object:
[
  {{
    "same_topic": true,
    "title": "Clean Combined Heading Without Date",
    "title_hi": "बिना तिथि का संयुक्त स्पष्ट हिंदी शीर्षक",
    "details": "...",
    "details_hi": "...",
    "additional_facts": ["..."],
    "additional_facts_hi": ["..."]
  }}
]
"""
        res = call_gemini_fn(merge_prompt) or []
        if res and isinstance(res[0], dict) and res[0].get("same_topic", True):
            merged_raw = res[0]
            combined_urls = list(dict.fromkeys(
                (prev_t.get("official_source_urls") or []) + (new_t.get("official_source_urls") or [])
            ))
            det_en = strip_official_and_additional(str(merged_raw.get("details", "")).strip() or new_t.get("details", ""))
            det_hi = strip_official_and_additional(str(merged_raw.get("details_hi", "")).strip() or new_t.get("details_hi", ""))

            raw_add_en = normalize_additional_facts(
                merged_raw.get("additional_facts")
                or (prev_t.get("additional_facts", []) + new_t.get("additional_facts", [])),
                max_facts=MAX_ADDITIONAL_FACTS,
            )
            raw_add_hi = normalize_additional_facts(
                merged_raw.get("additional_facts_hi")
                or (prev_t.get("additional_facts_hi", []) + new_t.get("additional_facts_hi", [])),
                max_facts=MAX_ADDITIONAL_FACTS,
            )
            add_en = filter_non_repeating_facts(det_en, raw_add_en)[:MAX_ADDITIONAL_FACTS]
            add_hi = filter_non_repeating_facts(det_hi, raw_add_hi)[:MAX_ADDITIONAL_FACTS]

            preserve_no_cap = is_long_form or is_no_cap_tile(prev_t) or is_no_cap_tile(new_t)
            if not preserve_no_cap:
                det_en = enforce_detailed_tile_cap(det_en, MAX_DETAILED_BULLETS, MAX_WORDS_PER_EN_BULLET)
                det_hi = enforce_detailed_tile_cap(det_hi, MAX_DETAILED_BULLETS, MAX_WORDS_PER_HI_BULLET)
                det_en = append_additional_facts_to_details(det_en, add_en, "Additional Facts", MAX_ADDITIONAL_FACTS)
                det_hi = append_additional_facts_to_details(det_hi, add_hi, "अतिरिक्त तथ्य", MAX_ADDITIONAL_FACTS)

            merged_tile = dict(prev_t)
            merged_tile.update({
                "date": preserved_event_date,
                "event_date": preserved_event_date,
                "title": str(merged_raw.get("title", new_t.get("title", prev_t.get("title", "")))).strip(),
                "title_hi": str(merged_raw.get("title_hi", new_t.get("title_hi", prev_t.get("title_hi", "")))).strip(),
                "lang_hi": str(merged_raw.get("title_hi", new_t.get("title_hi", prev_t.get("title_hi", "")))).strip(),
                "details": det_en,
                "details_hi": det_hi,
                "additional_facts": add_en,
                "additional_facts_hi": add_hi,
                "merged_updated": True,
                "_is_new_or_updated": True,
            })
            working_existing[match_idx] = attach_official_source_fields(
                merged_tile, candidate_urls=combined_urls, search_if_missing=False, max_links=max_links
            )
        else:
            untouched_new.append(new_t)

    return working_existing + untouched_new


def self_dedupe_existing_tiles(
    tiles: list[dict], today_str: str, call_gemini_fn, max_links: int = 3, is_long_form: bool = False
) -> list[dict]:
    cleaned: list[dict] = []
    for tile in tiles:
        cleaned = merge_same_topic_tiles(
            cleaned, [tile], today_str, call_gemini_fn, max_links=max_links, is_long_form=is_long_form
        )
    return cleaned


def merge_same_topic_short_notes(
    existing_notes: list[dict], new_notes: list[dict], today_str: str
) -> list[dict]:
    working = [dict(n) for n in existing_notes if not is_placeholder_record(n)]
    for nn in new_notes:
        if is_placeholder_record(nn) or is_duplicate_question(working, nn):
            continue
        match_idx = -1
        for idx, ex in enumerate(working):
            if ex.get("region") != nn.get("region"):
                continue
            if is_candidate_same_topic(
                ex.get("question", ""), nn.get("question", ""),
                ex.get("answer", ""), nn.get("answer", ""),
            ):
                match_idx = idx
                break
        if match_idx != -1:
            ex = working[match_idx]
            if not has_meaningful_new_addition(ex, nn):
                continue
            preserved_event_date = resolve_effective_event_date(ex, resolve_effective_event_date(nn, today_str))
            merged_facts_en = normalize_additional_facts(
                (nn.get("additional_facts") or []) + (ex.get("additional_facts") or []), max_facts=2
            )
            merged_facts_hi = normalize_additional_facts(
                (nn.get("additional_facts_hi") or []) + (ex.get("additional_facts_hi") or []), max_facts=2
            )
            updated = dict(ex)
            updated.update({
                "date": preserved_event_date,
                "event_date": preserved_event_date,
                "question": nn.get("question", ex.get("question", "")),
                "question_hi": nn.get("question_hi", ex.get("question_hi", "")),
                "answer": nn.get("answer", ex.get("answer", "")),
                "answer_hi": nn.get("answer_hi", ex.get("answer_hi", "")),
                "text": nn.get("question", ex.get("question", "")),
                "text_hi": nn.get("question_hi", ex.get("question_hi", "")),
                "additional_facts": merged_facts_en,
                "additional_facts_hi": merged_facts_hi,
                "_is_new_or_updated": True,
            })
            working[match_idx] = updated
        else:
            nn_copy = dict(nn)
            ev_dt = resolve_effective_event_date(nn_copy, today_str)
            nn_copy["date"] = ev_dt
            nn_copy["event_date"] = ev_dt
            nn_copy["_is_new_or_updated"] = True
            working.append(nn_copy)
    return working


def backfill_short_notes_additional_facts(short_notes: list[dict], call_gemini_fn) -> list[dict]:
    missing = [(idx, sn) for idx, sn in enumerate(short_notes) if not sn.get("additional_facts")]
    if not missing:
        return short_notes

    batch_size = 25
    updated = [dict(sn) for sn in short_notes]
    for start in range(0, len(missing), batch_size):
        chunk = missing[start:start + batch_size]
        payload = [
            {"idx": idx, "question": sn.get("question", ""), "answer": sn.get("answer", "")}
            for idx, sn in chunk
        ]
        prompt = f"""
For each Q&A item below, provide UP TO 2 major, specific exam facts in English ("additional_facts") and Hindi ("additional_facts_hi") that do NOT repeat the answer itself.
- Appointments/transfers/boards: ALWAYS include exact department/vibhag, post/designation name, cadre/batch, and predecessor if relevant.
- Sports: ALWAYS include exact event/discipline, medal, score/distance, venue, and edition/year.
- Schemes/awards/indices/budgets: Include ministry/body, year/edition, outlay/rank, previous-year comparison, or Haryana static-current anchor.
- Never write generic filler statements, bullet symbols, or labels inside the strings.
Output ONLY a valid JSON array:
[{{"idx": 0, "additional_facts": ["..."], "additional_facts_hi": ["..."]}}]

ITEMS:
{json.dumps(payload, ensure_ascii=False)}
"""
        res = call_gemini_fn(prompt) or []
        for entry in res:
            if isinstance(entry, dict) and "idx" in entry:
                i = entry["idx"]
                if 0 <= i < len(updated):
                    updated[i]["additional_facts"] = normalize_additional_facts(entry.get("additional_facts", []), max_facts=2)
                    updated[i]["additional_facts_hi"] = normalize_additional_facts(entry.get("additional_facts_hi", []), max_facts=2)
    return updated


def enrich_tiles_with_additional_facts(tiles: list[dict], call_gemini_fn) -> list[dict]:
    """Generate brand-new, non-repeating Additional Facts and filter out any paraphrased duplicates."""
    if not tiles:
        return tiles
    batch_size = 30
    facts_by_idx = {}

    for start_idx in range(0, len(tiles), batch_size):
        chunk = tiles[start_idx:start_idx + batch_size]
        payload = [
            {
                "idx": start_idx + i,
                "title": t.get("title", ""),
                "title_hi": t.get("title_hi", ""),
                "details": strip_official_and_additional(t.get("details", "")),
                "details_hi": strip_official_and_additional(t.get("details_hi", "")),
            }
            for i, t in enumerate(chunk)
        ]
        enrich_prompt = f"""
For each tile below, provide UP TO 3 brand-new, high-value exam facts in English ("additional_facts") and Hindi ("additional_facts_hi").

STRICT ANTI-REPETITION RULE:
- Do NOT repeat, paraphrase, or copy ANY figure, target, date, sentence, or fact that is ALREADY written in the tile's `details` or `details_hi` above.
- If a number (e.g., 4,845 crore, 10,000 houses, 1.3 lakh students, 13 issues / 6 resolved) is already in `details`, do NOT repeat it in `additional_facts`.
- ONLY include genuinely NEW context: e.g., related static GK, previous-year comparison, headquarter/statutory body, parent scheme/act, launch year, or extra officer/player/district detail not mentioned above.
- If there are NO genuinely new facts to add without repeating, return empty lists `[]`.
- Do NOT include leading labels or bullets inside the strings.

Output ONLY a valid JSON array:
[{{"idx": 0, "additional_facts": [], "additional_facts_hi": []}}]

TILES:
{json.dumps(payload, ensure_ascii=False)}
"""
        res = call_gemini_fn(enrich_prompt) or []
        for entry in res:
            if isinstance(entry, dict) and "idx" in entry:
                facts_by_idx[entry["idx"]] = {
                    "en": normalize_additional_facts(entry.get("additional_facts", []), max_facts=MAX_ADDITIONAL_FACTS),
                    "hi": normalize_additional_facts(entry.get("additional_facts_hi", []), max_facts=MAX_ADDITIONAL_FACTS),
                }

    updated_tiles = []
    for idx, tile in enumerate(tiles):
        tile_copy = dict(tile)
        found = facts_by_idx.get(idx, {"en": [], "hi": []})
        facts_en = filter_non_repeating_facts(tile_copy.get("details", ""), found["en"])[:MAX_ADDITIONAL_FACTS]
        facts_hi = filter_non_repeating_facts(tile_copy.get("details_hi", ""), found["hi"])[:MAX_ADDITIONAL_FACTS]
        tile_copy["additional_facts"] = facts_en
        tile_copy["additional_facts_hi"] = facts_hi
        tile_copy["details"] = append_additional_facts_to_details(
            tile_copy.get("details", ""), facts_en, "Additional Facts", max_facts=MAX_ADDITIONAL_FACTS
        )
        tile_copy["details_hi"] = append_additional_facts_to_details(
            tile_copy.get("details_hi", ""), facts_hi, "अतिरिक्त तथ्य", max_facts=MAX_ADDITIONAL_FACTS
        )
        updated_tiles.append(tile_copy)
    return updated_tiles


def needs_universal_specificity(record: dict) -> bool:
    blob = " ".join([
        str(record.get("title", "")),
        str(record.get("title_hi", "")),
        str(record.get("question", "")),
        str(record.get("question_hi", "")),
        str(record.get("answer", "")),
        str(record.get("answer_hi", "")),
        str(record.get("details", "")),
        str(record.get("details_hi", "")),
    ]).lower()

    if any(k in blob for k in SPECIFICITY_PATTERNS["appointment"]):
        if "narayanan" in blob or "नारायणन" in blob:
            return "youth empowerment" not in blob and "युवा सशक्तिकरण" not in blob
        if "rakesh gupta" in blob or "राकेश गुप्ता" in blob:
            return "finance" not in blob and "वित्त" not in blob and "health" not in blob

    if any(k in blob for k in SPECIFICITY_PATTERNS["sports"]):
        has_event = any(w in blob for w in (
            "javelin", "shooting", "wrestling", "boxing", "hockey", "badminton",
            "archery", "weightlifting", "athletics", "throw", "pistol", "rifle", "kabaddi",
            "भाला", "शूटिंग", "कुश्ती", "मुक्केबाजी", "हॉकी", "बैडमिंटन", "तीरंदाजी", "भारोत्तोलन", "कबड्डी",
        ))
        has_medal = any(w in blob for w in ("gold", "silver", "bronze", "winner", "title", "स्वर्ण", "रजत", "कांस्य", "विजेता"))
        if not (has_event and has_medal):
            return True

    if any(k in blob for k in SPECIFICITY_PATTERNS["award"]):
        if not re.search(r"\b20\d{2}\b", blob):
            return True

    return False


def enforce_universal_specificity(records: list[dict], call_gemini_fn, is_qa: bool = False) -> list[dict]:
    targets = [(i, r) for i, r in enumerate(records) if needs_universal_specificity(r)]
    if not targets:
        return records

    updated = [dict(r) for r in records]
    batch_size = 20
    for start in range(0, len(targets), batch_size):
        chunk = targets[start:start + batch_size]
        payload = [
            {
                "idx": i,
                "category": r.get("category", ""),
                "question": r.get("question", ""),
                "question_hi": r.get("question_hi", ""),
                "answer": r.get("answer", ""),
                "answer_hi": r.get("answer_hi", ""),
                "title": r.get("title", ""),
                "title_hi": r.get("title_hi", ""),
                "details": r.get("details", ""),
                "details_hi": r.get("details_hi", ""),
                "additional_facts": r.get("additional_facts", []),
                "additional_facts_hi": r.get("additional_facts_hi", []),
            }
            for i, r in chunk
        ]
        prompt = f"""
Rewrite the records below so every single record is factually accurate and completely unambiguous for competitive exams.
Rules:
- Appointments/Reshuffles/Boards: ALWAYS include Officer + cadre/batch (if known) + EXACT post/designation name + EXACT department/vibhag/ministry/office (e.g., S. Narayanan IFoS 1997 = Principal Secretary, Youth Empowerment & Entrepreneurship; Dr. Rakesh Gupta IAS 1997 = Principal Secretary to CM).
- Sports: ALWAYS include Athlete/Team + district/origin (if Haryana) + EXACT event/sport/weight category + EXACT medal/result (Gold/Silver/Bronze) + score/distance (if known) + Edition/City/Year.
- Schemes/Awards/Indices/Budgets: Include exact ministry/conferring body, edition/year, rank/outlay/base year, target deadline, and key distinguishing facts.
- For Q&A (is_qa={str(is_qa).lower()}): keep exact qualifying details in BOTH question/answer and up to 2 concrete additional_facts (no generic filler).
- For Detailed/Long Form: keep standard 4-bullet structure (Detailed) with max 3 concrete non-repeating additional_facts.
Return ONLY a valid JSON array of objects with "idx" and the updated fields.

RECORDS:
{json.dumps(payload, ensure_ascii=False)}
"""
        res = call_gemini_fn(prompt) or []
        for entry in res:
            if isinstance(entry, dict) and isinstance(entry.get("idx"), int):
                i = entry["idx"]
                if 0 <= i < len(updated):
                    for k in (
                        "question", "question_hi", "answer", "answer_hi",
                        "title", "title_hi", "details", "details_hi",
                        "additional_facts", "additional_facts_hi",
                    ):
                        if k in entry and entry[k]:
                            updated[i][k] = entry[k]
                    if is_qa and updated[i].get("question"):
                        updated[i]["text"] = updated[i]["question"]
                        updated[i]["text_hi"] = updated[i].get("question_hi", "")
    return updated


def ensure_event_date_key_point(record: dict, fallback_date: str) -> dict:
    """Ensure Detailed and Long Form tiles explicitly include an Event Date key point without double labels."""
    updated = dict(record)
    ev_date = resolve_effective_event_date(updated, fallback_date)
    updated["date"] = ev_date
    updated["event_date"] = ev_date

    det_en = str(updated.get("details") or "").strip()
    det_hi = str(updated.get("details_hi") or "").strip()

    if det_en and "event date" not in det_en.lower() and ev_date.lower() not in det_en.lower():
        if det_en.startswith("•"):
            parts = det_en.splitlines()
            first = re.sub(r"^•\s*(?:Key Event / Context|Event Date & Context)\s*:?\s*", "", parts[0], flags=re.IGNORECASE).strip()
            parts[0] = f"• Event Date & Context: {ev_date} — {first}"
            det_en = "\n".join(parts)
        else:
            det_en = f"• Event Date & Context: {ev_date} — {det_en}"

    if det_hi and "घटना तिथि" not in det_hi and "तिथि" not in det_hi and ev_date.lower() not in det_hi.lower():
        if det_hi.startswith("•"):
            parts = det_hi.splitlines()
            first = re.sub(r"^•\s*(?:मुख्य बिंदु / संदर्भ|घटना तिथि व संदर्भ)\s*:?\s*", "", parts[0], flags=re.IGNORECASE).strip()
            parts[0] = f"• घटना तिथि व संदर्भ: {ev_date} — {first}"
            det_hi = "\n".join(parts)
        else:
            det_hi = f"• घटना तिथि व संदर्भ: {ev_date} — {det_hi}"

    updated["details"] = det_en
    updated["details_hi"] = det_hi
    return updated


DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")


def has_hindi_text(text: str) -> bool:
    return bool(text and len(DEVANAGARI_RE.findall(text)) >= 3)


def repair_missing_hindi_short_notes(short_notes: list[dict], call_gemini_fn) -> list[dict]:
    """Fix existing or newly generated Q&A items that have missing/empty Hindi questions or answers."""
    if not short_notes:
        return short_notes
    updated = [dict(sn) for sn in short_notes]
    batch_size = 20
    max_passes = 5

    for _ in range(max_passes):
        targets = [
            (idx, sn) for idx, sn in enumerate(updated)
            if (sn.get("question") and not has_hindi_text(sn.get("question_hi", "")))
            or (sn.get("answer") and not has_hindi_text(sn.get("answer_hi", "")))
        ]
        if not targets:
            break
        progressed = False
        for start in range(0, len(targets), batch_size):
            chunk = targets[start:start + batch_size]
            payload = [
                {
                    "idx": idx,
                    "question": sn.get("question", ""),
                    "question_hi": sn.get("question_hi", ""),
                    "answer": sn.get("answer", ""),
                    "answer_hi": sn.get("answer_hi", ""),
                }
                for idx, sn in chunk
            ]
            prompt = f"""
Translate the missing Hindi fields accurately for competitive exam Q&A (HSSC, HCS, SSC, UPSC style).
Rules:
- If "question_hi" is empty or non-Hindi, provide natural, accurate Hindi in "question_hi".
- If "answer_hi" is empty or non-Hindi, provide concise, accurate Hindi in "answer_hi".
- Keep numbers, dates, names, acts, and abbreviations accurate.
Return ONLY a valid JSON array:
[{{"idx": 0, "question_hi": "...", "answer_hi": "..."}}]

ITEMS:
{json.dumps(payload, ensure_ascii=False)}
"""
            res = call_gemini_fn(prompt) or []
            for entry in res:
                if isinstance(entry, dict) and isinstance(entry.get("idx"), int):
                    i = entry["idx"]
                    if 0 <= i < len(updated):
                        q_hi_new = re.sub(r"\s+", " ", str(entry.get("question_hi") or "")).strip()
                        a_hi_new = re.sub(r"\s+", " ", str(entry.get("answer_hi") or "")).strip()
                        if has_hindi_text(q_hi_new) and not has_hindi_text(updated[i].get("question_hi", "")):
                            updated[i]["question_hi"] = q_hi_new
                            updated[i]["text_hi"] = q_hi_new
                            progressed = True
                        if has_hindi_text(a_hi_new) and not has_hindi_text(updated[i].get("answer_hi", "")):
                            updated[i]["answer_hi"] = a_hi_new
                            progressed = True
        if not progressed:
            break

    for sc in updated:
        if sc.get("question_hi"):
            sc["text_hi"] = sc["question_hi"]
    return updated


def sanitize_pib_records(records: list[dict]) -> list[dict]:
    """Keep pib.gov.in verification URLs while removing visible 'PIB' badge text and dead domains."""
    cleaned = []
    for r in records:
        if is_incomplete_tile(r):
            continue
        rc = dict(r)
        rc["source_badge"] = "CA"
        rc["is_pib"] = False
        if is_no_cap_tile(rc):
            rc["no_word_cap"] = True
        urls = [u for u in (rc.get("official_source_urls") or []) if get_domain_label(u) not in DEAD_OFFICIAL_HOSTS]
        if not urls:
            urls = ["https://pib.gov.in/"]
        links = [
            {"domain": get_domain_label(u), "label": format_display_site(u), "url": u}
            for u in urls[:3]
        ]
        rc["official_source_urls"] = urls[:3]
        rc["official_source_domains"] = [get_domain_label(u) for u in urls[:3]]
        rc["official_source_links"] = links
        rc["official_source_url"] = urls[0]
        rc["official_source_domain"] = get_domain_label(urls[0])
        rc["details"] = append_official_websites_to_details(rc.get("details", ""), urls[:3], "Official Website", max_links=3)
        rc["details_hi"] = append_official_websites_to_details(rc.get("details_hi", ""), urls[:3], "आधिकारिक वेबसाइट", max_links=3)
        cleaned.append(rc)
    return cleaned


def call_gemini_grounded_json(client, models_to_try: list[str], prompt_text: str):
    """
    Two-step grounded fetch:
    1) Call Gemini with Google Search grounding WITHOUT response_mime_type="application/json".
    2) Extract/normalize the grounded text into a JSON array via a clean JSON call.
    """
    grounded_text = ""
    for model_name in models_to_try:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt_text,
                    config=types.GenerateContentConfig(
                        tools=[{"google_search": {}}],
                        temperature=0.1,
                        max_output_tokens=16384,
                    ),
                )
                txt = (response.text or "").strip()
                if txt:
                    grounded_text = txt
                    print(f"[GROUNDING OK] model={model_name} chars={len(txt)}")
                    break
            except Exception as e:
                err_str = str(e)
                print(f"[GROUNDING ERR] model={model_name} attempt={attempt+1}: {err_str[:220]}")
                if "404" in err_str or "NOT_FOUND" in err_str:
                    break
                if ("429" in err_str or "RESOURCE_EXHAUSTED" in err_str) and attempt < 1:
                    time.sleep(15 * (attempt + 1))
                elif any(code in err_str for code in ("503", "500", "504", "UNAVAILABLE")) and attempt < 1:
                    time.sleep(5 * (attempt + 1))
                else:
                    break
        if grounded_text:
            break

    if not grounded_text:
        return None

    cleaned = grounded_text
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list) and parsed:
            return parsed
        if isinstance(parsed, dict):
            return [parsed]
    except Exception:
        pass

    struct_prompt = f"""
Convert the following grounded search findings into a valid JSON array with 1 object.
Preserve EVERY officer/player name, batch/cadre, department, additional charge, medal, category, venue, date, and official .gov.in/.nic.in URL without summarizing or dropping rows.

GROUNDED FINDINGS:
{grounded_text[:14000]}

Return ONLY a JSON array:
[
  {{
    "title": "...",
    "title_hi": "...",
    "details": "...",
    "details_hi": "...",
    "official_source_urls": []
  }}
]
"""
    for model_name in models_to_try:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=struct_prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1,
                    max_output_tokens=16384,
                ),
            )
            raw = (resp.text or "").strip()
            if raw.startswith("```"):
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
            parsed = json.loads(raw)
            if isinstance(parsed, list) and parsed:
                return parsed
            if isinstance(parsed, dict):
                return [parsed]
        except Exception as e:
            print(f"[STRUCT ERR] model={model_name}: {str(e)[:180]}")
            continue
    return None


ROSTER_TRIGGER_KEYWORDS = (
    # Postings / Reshuffles / Transfers
    "reshuffle", "transfer", "posting", "postings", "additional charge",
    "ias", "hcs", "ips", "ifos", "तबादल", "फेरबदल", "अतिरिक्त प्रभार",
    # Sports / Medals
    "medal", "medallist", "medalist", "gold", "silver", "bronze", "championship",
    "tournament", "khel mahakumbh", "commonwealth", "asian games", "olympic", "paralympic",
    "पदक", "स्वर्ण", "रजत", "कांस्य", "खेल महाकुंभ", "चैंपियनशिप",
    # Major Multi-Entry Lists (Awards & Budget)
    "padma", "award", "bharat ratna", "khel ratna", "arjuna", "budget", "outlay",
    "पुरस्कार", "पद्म", "बजट",
)


def needs_full_roster_enrichment(tile: dict, force_recheck: bool = False) -> bool:
    """Only run Google Search for high-importance list topics (postings, sports medals, awards, budgets)."""
    if not is_no_cap_tile(tile):
        return False
    blob = " ".join([
        str(tile.get("title", "")),
        str(tile.get("title_hi", "")),
        str(tile.get("category", "")),
    ]).lower()
    is_roster_topic = any(k in blob for k in ROSTER_TRIGGER_KEYWORDS)
    if not is_roster_topic:
        return False
    if force_recheck:
        return True
    det_en = (tile.get("details") or "").strip()
    det_hi = (tile.get("details_hi") or "").strip()
    return not tile.get("roster_enriched") or len(det_en.split()) < 260 or len(det_hi.split()) < 260


def enrich_no_cap_rosters_with_search(
    tiles: list[dict],
    client,
    models_to_try: list[str],
    force_recheck: bool = False,
    max_search_calls: int = 5,
) -> list[dict]:
    """
    Use Google Search ONLY on important list tiles (postings, medals, awards, budgets).
    KEEP all previous winners/officers already in the tile and APPEND only newly found ones.
    """
    if not tiles:
        return tiles

    updated_tiles = []
    search_calls_used = 0

    for tile in tiles:
        if search_calls_used >= max_search_calls or not needs_full_roster_enrichment(tile, force_recheck=force_recheck):
            updated_tiles.append(tile)
            continue

        search_calls_used += 1
        title = tile.get("title", "")
        title_hi = tile.get("title_hi", "")
        region = tile.get("region", "India")
        ev_date = resolve_effective_event_date(tile, tile.get("date", ""))
        existing_en = strip_official_line(tile.get("details", ""))
        existing_hi = strip_official_line(tile.get("details_hi", ""))

        prompt = f"""
Use Google Search to check for NEW additions and missing entries for this important list topic:
Topic (EN): {title}
Topic (HI): {title_hi}
Region: {region}
Event Date: {ev_date}

EXISTING INFORMATION ALREADY IN THE TILE (MUST BE 100% PRESERVED):
EN:
{existing_en}

HI:
{existing_hi}

CRITICAL RULES:
1. KEEP EVERY SINGLE previously listed officer, player, medal, awardee, and figure from the EXISTING INFORMATION above. Do NOT delete any existing winner or posting.
2. Search Google ONLY for:
   - If POSTINGS / RESHUFFLES: any additional officers transferred/posted or given additional charge in the same order/reshuffle (Officer Name | Cadre/Batch | Exact Post / Department / Additional Charge | Order Date).
   - If SPORTS / MEDALS: any newly won medals or additional confirmed medal winners (Player Name | Gold/Silver/Bronze | Event/Category | Score/Distance | Village/District if stated | Tournament/Dates).
   - If BUDGET / AWARDS: any missing key allocations, schemes, or awardees.
3. APPEND the new entries cleanly without repeating or duplicating rows that are already present.
4. Never invent names, batches, villages, or medals.
5. Return ONLY a valid JSON array with 1 object containing the COMPLETE merged EN ("details") and HI ("details_hi") lists:
[
  {{
    "title": "{title}",
    "title_hi": "{title_hi}",
    "details": "...",
    "details_hi": "...",
    "official_source_urls": []
  }}
]
"""
        res = call_gemini_grounded_json(client, models_to_try, prompt)
        t_copy = dict(tile)
        if res and isinstance(res[0], dict):
            r = res[0]
            new_det_en = str(r.get("details") or "").strip()
            new_det_hi = str(r.get("details_hi") or "").strip()
            if new_det_en and has_meaningful_new_addition({"details": existing_en}, {"details": new_det_en}):
                t_copy["title"] = str(r.get("title") or t_copy.get("title", "")).strip()
                t_copy["title_hi"] = str(r.get("title_hi") or t_copy.get("title_hi", "")).strip()
                t_copy["lang_hi"] = t_copy["title_hi"]
                t_copy["details"] = new_det_en
                t_copy["details_hi"] = new_det_hi or t_copy.get("details_hi", "")
                t_copy["no_word_cap"] = True
                t_copy["roster_enriched"] = True
                t_copy["_is_new_or_updated"] = True
                extra_urls = [u for u in (r.get("official_source_urls") or []) if isinstance(u, str) and is_official_url(u)]
                if extra_urls:
                    merged_urls = list(dict.fromkeys((t_copy.get("official_source_urls") or []) + extra_urls))
                    t_copy = attach_official_source_fields(t_copy, candidate_urls=merged_urls, search_if_missing=False, max_links=3)
        updated_tiles.append(t_copy)
        time.sleep(2)

    print(f"[ROSTER SEARCH] Used {search_calls_used}/{max_search_calls} Google Search calls on important list topics.")
    return updated_tiles


def strip_internal_flags(records: list[dict]) -> list[dict]:
    cleaned = []
    for r in records:
        rc = dict(r)
        rc.pop("_is_new_or_updated", None)
        cleaned.append(rc)
    return cleaned


def build_short_notes_disclaimer(short_notes: list[dict]) -> tuple[list[dict], list[str], str, str]:
    unique_links: list[dict] = []
    unique_urls: list[str] = []
    seen_hosts: set[str] = set()

    for note in short_notes:
        note_urls = note.get("_internal_official_urls") or []
        if not note_urls:
            note_urls, _ = resolve_official_urls_for_item(note, search_if_missing=False, max_links=2)
        for u in note_urls:
            norm = normalize_url(u)
            if norm and is_official_url(norm):
                host = get_domain_label(norm)
                if host not in seen_hosts:
                    seen_hosts.add(host)
                    unique_urls.append(norm)
                    unique_links.append({
                        "domain": host, "label": format_display_site(host), "url": norm
                    })

    if not unique_links:
        for default_u in ("https://pib.gov.in/", "https://www.india.gov.in/"):
            host = get_domain_label(default_u)
            if host not in seen_hosts:
                seen_hosts.add(host)
                unique_urls.append(default_u)
                unique_links.append({
                    "domain": host, "label": format_display_site(host), "url": default_u
                })

    disclaimer_en = (
        "Disclaimer: This is not a government app and does not represent any government body, ministry, or official authority. "
        "It is made only for educational purposes. Always verify government schemes, policies, dates, and information "
        "through official government websites. We provide some links so you can verify information, and you can also verify "
        "information from other official government websites on your own."
    )
    disclaimer_hi = (
        "अस्वीकरण: यह कोई सरकारी ऐप नहीं है और किसी भी सरकारी संस्था, मंत्रालय या आधिकारिक प्राधिकरण का प्रतिनिधित्व नहीं करता है। "
        "यह केवल शैक्षणिक उद्देश्य के लिए बनाया गया है। सरकारी योजनाओं, नीतियों, तिथियों और जानकारियों की हमेशा आधिकारिक सरकारी वेबसाइट "
        "के माध्यम से पुष्टि करें। सुविधा के लिए हम कुछ लिंक देते हैं, और आप अन्य आधिकारिक सरकारी वेबसाइटों से भी स्वयं जानकारी सत्यापित कर सकते हैं।"
    )
    filtered_links = [lk for lk in unique_links if lk.get("domain") not in DEAD_OFFICIAL_HOSTS]
    filtered_urls = [u for u in unique_urls if get_domain_label(u) not in DEAD_OFFICIAL_HOSTS]
    return filtered_links, filtered_urls, disclaimer_en, disclaimer_hi


def build_short_notes_prompt(
    win_start: str, win_end: str, h_text: str, i_text: str, p_text: str,
    newspaper_text: str, detailed_reference_text: str = "",
    target_count: int = 70, incremental_note: str = "", blacklist_text: str = "",
) -> str:
    return f"""
Role: Competitive Exam Current Affairs Question-Answer Compiler (HSSC, HCS, SSC, Railways, Defence & UPSC style — matching top Hindi/English exam PDFs).
Active Section Window: {win_start} to {win_end}.
{incremental_note}

ALREADY COVERED (DO NOT REPEAT unless a genuinely new fact/number/medal/posting was added):
{blacklist_text or "- None"}

RULES:
- Convert every high-yield exam fact — both BIG national events and SMALL state/district-level events — from the raw headlines, newspapers, AND detailed tiles below into crisp, self-contained **Q&A pairs** (`question`, `question_hi`, `answer`, `answer_hi`).
- Use each item's ACTUAL EVENT DATE in `date` (DD MMM YYYY), NOT today's publish date.
- QUESTION VARIETY (mirroring exam PDFs):
  * Who / Appointments / Boards: exact name + cadre/batch + post/designation + department/vibhag + predecessor.
  * Where / Infrastructure & Firsts: exact district/village + acreage/capacity/cost (e.g., first in India/Haryana).
  * How Much / Policy & Rules: exact outlay, subsidy, quorum %, income limit, target deadline year, base year.
  * What Rank / Reports: publishing agency + rank/score + previous-year rank comparison.
  * Sports: athlete + district/state + tournament + edition/host + weight/event category + medal + score/distance.
  * Awards, Culture, Books, Days & Portals: conferring body, edition, theme, partner country/state, author, app/chatbot department.
- For EVERY Q&A item, include UP TO 2 major, specific **`additional_facts`** (EN) and **`additional_facts_hi`** (HI) with comparative/historical/static-current anchors—never repeat the answer itself or write generic filler.
- Avoid duplicate questions on the same topic; no job/recruitment notices, no crime/accidents, no political speeches, no coaching/Telegram promos, and no URLs inside fields.
- Aim for up to {target_count}+ distinct Q&A items across Haryana and National/International GS.

RAW HARYANA HEADLINES:
{h_text or "- None"}

RAW INDIA HEADLINES:
{i_text or "- None"}

RAW PIB HEADLINES:
{p_text or "- None"}

OFFICIAL & NEWSPAPER RSS HEADLINES:
{newspaper_text or "- None"}

DETAILED / STANDARD TILES REFERENCE:
{detailed_reference_text or "- None"}

Output ONLY a valid JSON array:
[
  {{
    "date": "DD MMM YYYY",
    "region": "Haryana",
    "category": "Schemes & Welfare",
    "question": "Clear, exam-oriented question in English?",
    "question_hi": "हिंदी में स्पष्ट व परीक्षा-उपयोगी प्रश्न?",
    "answer": "Concise, exact factual answer in English.",
    "answer_hi": "हिंदी में सटीक व संक्षिप्त उत्तर।",
    "additional_facts": ["Major Fact 1", "Major Fact 2"],
    "additional_facts_hi": ["प्रमुख तथ्य 1", "प्रमुख तथ्य 2"],
    "official_source_url": ""
  }}
]
"""


def build_ca_prompt(
    win_start: str, win_end: str, h_text: str, i_text: str,
    target_items: int = 60, incremental_note: str = "", blacklist_text: str = "",
) -> str:
    return f"""
Role: Exam-Oriented General Studies & Current Affairs Compiler (RWA GS Sudha, Drishti IAS, HSSC, HCS, SSC, UPSC style).
Active Section Window: {win_start} to {win_end}.
{incremental_note}

ALREADY COVERED (DO NOT REPEAT unchanged matches/events unless a new medal/winner/posting was added):
{blacklist_text or "- None"}

RULES:
- Include every distinct, verified current event (both major national events and smaller Haryana district/institutional updates) from the supplied headlines (aim for {target_items}+ items on full runs; NO upper cap). Do NOT create duplicate tiles for the same topic.
- Use each item's ACTUAL EVENT DATE in `date` (DD MMM YYYY), NOT today's publish date.
- For NORMAL topics, use 4 "• " bullet points (~110–145 words total).
- **NO WORD LIMIT / NO BULLET CAP FOR HIGH-IMPORTANCE TOPICS** (sports medal winners, tournament tallies, IAS/HCS/IPS/IFoS postings & reshuffles, multi-category awards, budgets):
  * SPORTS & MEDAL ROSTERS: List EVERY confirmed medal winner in the source with: Player Name | Medal (Gold/Silver/Bronze) | Exact Sport / Weight or Event Category | Score/Distance (if given) | Village/District (if stated in source; otherwise write 'Not specified') | Tournament, Dates & Venue.
  * POSTINGS / RESHUFFLES: List EVERY officer in the source with: Officer Name | Cadre/Batch (if stated) | Exact New Post / Department / Additional Charge | Predecessor / Order Date.
  * HARYANA PLAYERS EXTRA TILE: Whenever Haryana athletes win medals in a tournament, emit an ADDITIONAL dedicated tile with `region: "Haryana"`, `is_haryana_roster: true`, and title like `"Haryana Medallists Roster: <Tournament Name>"` (`"हरियाणा पदक विजेता सूची: <टूर्नामेंट>"`) listing every Haryana player's name, medal, sports category, village/district, and venue/date details.
  * Mark such exhaustive tiles with `"no_word_cap": true`.
- Standard bullet labels in EN and HI:
  EN: • Event Date & Context: <DD MMM YYYY or date range> — ... / • Major Highlights & Figures: ... / • Significance / Impact: ... / • Exam Point: ...
  HI: • घटना तिथि व संदर्भ: <DD MMM YYYY या अवधि> — ... / • प्रमुख तथ्य व आँकड़े: ... / • महत्व व प्रभाव: ... / • परीक्षा बिंदु: ...
- Include exact departments/vibhags, post/designation names, cadres/batches, village/district, acreage/cost/outlay, sports events/medals/distances, ranks, base years, and statutory/constitutional anchors.
- Clean headings WITHOUT dates inside "title" or "title_hi". No job/recruitment notices, no MCQs/Q&A, no crime/accidents, and no coaching/Telegram promos.

HARYANA HEADLINES:
{h_text or "- None"}

INDIA HEADLINES:
{i_text or "- None"}

Output ONLY a valid JSON array:
[
  {{
    "date": "DD MMM YYYY",
    "region": "Haryana",
    "category": "Schemes & Welfare",
    "title": "Clean Topic Heading Without Date",
    "title_hi": "बिना तिथि का स्पष्ट हिंदी शीर्षक",
    "details": "• Event Date & Context: DD MMM YYYY — ...\\n• Major Highlights & Figures: ...\\n• Significance / Impact: ...\\n• Exam Point: ...",
    "details_hi": "• घटना तिथि व संदर्भ: DD MMM YYYY — ...\\n• प्रमुख तथ्य व आँकड़े: ...\\n• महत्व व प्रभाव: ...\\n• परीक्षा बिंदु: ...",
    "official_source_url": ""
  }}
]
"""


def build_long_form_prompt(
    win_start: str, win_end: str, h_text: str, i_text: str, p_text: str,
    incremental_note: str = "", blacklist_text: str = "",
) -> str:
    return f"""
Role: Comprehensive Long-Form Current Affairs & GS Compiler inspired by Union/State Budgets (Pariksha Prahar), Grand Slams, Award Compilations (Pariksha Bindu), and Major Summits.
Active Section Window (Rolling 1 Month): {win_start} to {win_end}.
{incremental_note}

ALREADY COVERED (DO NOT REPEAT unchanged topics unless a new medal/winner/posting/allocation was added):
{blacklist_text or "- None"}

STRICT SELECTIVITY & UNLIMITED LENGTH RULE:
- Include ONLY major, data-heavy, multi-dimensional topics that contain far too much information to fit in a Standard Detailed tile (e.g., Budgets, major FTAs, flagship schemes, Grand Slams, multi-category awards, Ramsar/UNESCO compilations, major state/national summits).
- **NO UPPER WORD LIMIT** for ANY medal table, tournament roster, Haryana players' breakdown (name, medal, category, village/district if in source, venue & dates), bureaucratic reshuffle/posting order (every officer, batch/cadre, exact post/department/additional charge), multi-category award list, or budget.
- Never summarize 'several players won medals' or '6 officers transferred' when names/details appear in the headlines/context—ALWAYS list every single confirmed name and role.
- Do NOT repeat the same topic in multiple tiles.

1. Each item MUST contain:
   - "date": Exact event date in "DD MMM YYYY" format within {win_start} to {win_end}
   - "region": "Haryana" OR "India"
   - "category": Subject/Topic name
   - "title": Clean Long Form heading WITHOUT dates
   - "title_hi": हिंदी में स्पष्ट व विस्तृत शीर्षक बिना तिथि के
   - "details": Exhaustive multi-section Long Form notes in English (NO upper word limit).
   - "details_hi": हिंदी में अत्यंत विस्तृत बहु-बिंदु लॉन्ग-फॉर्म नोट्स (कोई अधिकतम शब्द सीमा नहीं)।
   - "official_source_urls": Array of up to 3 relevant official government/ministry/institution URLs.

HARYANA HEADLINES:
{h_text or "- None"}

INDIA HEADLINES:
{i_text or "- None"}

PIB HEADLINES:
{p_text or "- None"}

Output ONLY a valid JSON array:
[
  {{
    "date": "DD MMM YYYY",
    "region": "India",
    "category": "Economy & Trade",
    "title": "Clean Long Form Topic Heading Without Date",
    "title_hi": "बिना तिथि का स्पष्ट लॉन्ग-फॉर्म हिंदी शीर्षक",
    "details": "• Key Event Date(s) & Timeline: DD MMM YYYY (or range / launch / effective date) ...\\n• Background & Context: ...\\n• Key Provisions, Figures & Category Breakdown: ...\\n• Institutional, Policy & Legal Linkages: ...\\n• Regional & Sectoral Impact: ...\\n• Additional Points: ...\\n• Exam Perspective: ...",
    "details_hi": "• प्रमुख घटना तिथि व समयरेखा: DD MMM YYYY (या अवधि / लागू तिथि) ...\\n• पृष्ठभूमि एवं संदर्भ: ...\\n• प्रमुख प्रावधान, आँकड़े एवं श्रेणीवार विवरण: ...\\n• संस्थागत, नीतिगत एवं कानूनी आयाम: ...\\n• क्षेत्रीय एवं क्षेत्रवार प्रभाव: ...\\n• अतिरिक्त बिंदु: ...\\n• परीक्षा दृष्टिकोण: ...",
    "official_source_urls": ["https://pib.gov.in/", "https://www.india.gov.in/"]
  }}
]
"""


def build_pib_prompt(
    win_start: str, win_end: str, p_text: str,
    incremental_note: str = "", blacklist_text: str = "",
) -> str:
    return f"""
Role: Official PIB Exam Notes Compiler for UPSC, SSC, Railways, and State PCS/HSSC.
Active Section Window: {win_start} to {win_end}.
{incremental_note}

ALREADY COVERED (DO NOT REPEAT unchanged releases):
{blacklist_text or "- None"}

Generate concise PIB tiles in the exact same 4-bullet structure as Standard Detailed Notes (~110–145 words total across all 4 bullets) without using "PIB" as a visible badge or category label. Include exact ministries, departments, designations, figures, and statutory details.
PIB HEADLINES:
{p_text or "- None"}

Output ONLY a valid JSON array:
[
  {{
    "date": "DD MMM YYYY",
    "region": "India",
    "source_badge": "CA",
    "is_pib": true,
    "category": "Governance & Rural Development",
    "title": "Clean Topic Heading Without Date",
    "title_hi": "बिना तिथि का स्पष्ट हिंदी शीर्षक",
    "details": "• Key Event / Context: ...\\n• Major Highlights & Figures: ...\\n• Significance / Impact: ...\\n• Exam Point: ...",
    "details_hi": "• मुख्य बिंदु / संदर्भ: ...\\n• प्रमुख तथ्य व आँकड़े: ...\\n• महत्व व प्रभाव: ...\\n• परीक्षा बिंदु: ...",
    "official_source_url": "https://pib.gov.in/"
  }}
]
"""


def format_detailed_tiles_for_short_notes(tiles: list[dict], limit: int = 85) -> str:
    lines = []
    for t in tiles[:limit]:
        dt = str(t.get("event_date") or t.get("date", "")).strip()
        reg = str(t.get("region", "")).strip()
        cat = str(t.get("category", "")).strip()
        title_en = str(t.get("title", "")).strip()
        title_hi = str(t.get("title_hi", "")).strip()
        det_en = re.sub(r"\s+", " ", strip_official_and_additional(t.get("details", ""))).strip()[:260]
        det_hi = re.sub(r"\s+", " ", strip_official_and_additional(t.get("details_hi", ""))).strip()[:260]
        lines.append(f"- [{dt} | {reg} | {cat}] EN: {title_en} — {det_en} | HI: {title_hi} — {det_hi}")
    return "\n".join(lines)


def summarize_verification(records: list[dict]) -> dict[str, int]:
    verified = sum(1 for r in records if r.get("official_source_verified"))
    cross_verified = sum(1 for r in records if r.get("cross_verified"))
    total = len(records)
    return {
        "verified": verified,
        "cross_verified": cross_verified,
        "fallback_or_default": total - verified,
        "total": total,
    }


def main():
    now_ist = datetime.now(IST)
    today_date = now_ist.date()
    today_str = now_ist.strftime("%d %b %Y")
    end_date = today_str

    start_1w_date = today_date - timedelta(days=7)
    start_date_1w = start_1w_date.strftime("%d %b %Y")
    start_1m_date = today_date - timedelta(days=30)
    start_date_1m = start_1m_date.strftime("%d %b %Y")

    min_tiles = 55
    min_short_notes = 65

    prev_ca_data = load_existing_json("c_affairs.json")
    prev_pib_data = load_existing_json("pib.json")

    since_dt, lookback_hours, is_initial_bootstrap = compute_incremental_since_dt(prev_ca_data, now_ist)
    incremental_prompt_note = (
        ""
        if is_initial_bootstrap
        else (
            f"STRICT INCREMENTAL RULE: Only extract events published between "
            f"{since_dt.strftime('%d %b %Y, %I:%M %p IST')} and {now_ist.strftime('%d %b %Y, %I:%M %p IST')}."
        )
    )

    retained_short_notes = [
        dict(sn) for sn in prev_ca_data.get("short_notes", [])
        if isinstance(sn, dict) and sn.get("question") and not is_placeholder_record(sn)
        and is_within_window(resolve_effective_event_date(sn, today_str), start_1w_date, today_date)
    ]
    retained_standard_items = [
        dict(it) for it in prev_ca_data.get("items", [])
        if isinstance(it, dict) and not is_incomplete_tile(it)
        and is_within_window(resolve_effective_event_date(it, today_str), start_1w_date, today_date)
    ]
    retained_long_form_items = [
        dict(lf) for lf in prev_ca_data.get("long_form_items", [])
        if isinstance(lf, dict) and not is_incomplete_tile(lf)
        and is_within_window(resolve_effective_event_date(lf, today_str), start_1m_date, today_date)
    ]
    prev_pib_list = prev_pib_data.get("items", []) or prev_ca_data.get("pib_items", [])
    retained_pib_items = [
        dict(pb) for pb in prev_pib_list
        if isinstance(pb, dict) and not is_incomplete_tile(pb)
        and is_within_window(resolve_effective_event_date(pb, today_str), start_1w_date, today_date)
    ]

    haryana_queries = [
        "Haryana government scheme OR Haryana cabinet OR Nayab Singh Saini OR Haryana budget",
        "Haryana appointment OR Chief Secretary Haryana OR Anurag Rastogi OR HSSC OR HPSC OR Haryana board chairman",
        "Haryana sports medal OR Haryana athlete OR Kurukshetra OR Gita Mahotsav OR Surajkund OR Gurugram",
        "Haryana AI mission OR Haryana drone OR hydrogen train OR Haryana infrastructure IMT OR portal app",
        "Haryana agriculture MSP OR Bhavantar Bharpai OR Aravalli Haryana OR wetland Haryana OR Kalesar",
        "Haryana university OR scholarship OR hospital OR TB OR HIV OR police OR panchayat OR municipal",
        "Haryana award OR Padma OR Vigyan Ratna OR film festival OR mountaineer OR swimmer",
    ]
    india_queries = [
        "India Union Cabinet scheme OR government policy OR welfare scheme India",
        "Supreme Court judgment OR Parliament bill OR Constitutional amendment OR Election Commission India",
        "RBI monetary policy OR India GDP growth OR GST collection OR banking finance India",
        "ISRO space mission OR DRDO missile test OR Indian Navy Army Air Force exercise",
        "India science technology OR AI mission OR biotechnology OR health discovery OR portal chatbot",
        "India environment OR Ramsar site OR tiger reserve OR UNESCO heritage site India",
        "India geography river dam project OR national park OR infrastructure expressway OR tunnel",
        "India art culture OR GI tag OR festival OR books authors awards honours Padma",
        "India international summit OR bilateral MoU OR global index ranking OR important day theme",
        "India sports championship OR Grand Slam OR World Cup OR Commonwealth OR Asian Games medal",
    ] + INTERNAL_STAT_RSS_QUERIES
    pib_queries = [
        "site:pib.gov.in Press Information Bureau India",
        "PIB release India ministry scheme cabinet mission",
        "PIB Press Information Bureau environment science economy agriculture culture sports",
    ]

    discovered_official_urls: dict[str, list[str]] = {}
    haryana_news, h_urls, h_count = get_combined_rss(haryana_queries, window_days=8, max_per_query=95, since_dt=since_dt, now_ist=now_ist)
    india_news, i_urls, i_count = get_combined_rss(india_queries, window_days=8, max_per_query=95, since_dt=since_dt, now_ist=now_ist)
    pib_news, p_urls, p_count = get_combined_rss(pib_queries, window_days=8, max_per_query=85, since_dt=since_dt, now_ist=now_ist)
    newspaper_news, np_urls, np_count = get_direct_newspaper_rss(max_per_feed=35, since_dt=since_dt, now_ist=now_ist)
    for d in (h_urls, i_urls, p_urls, np_urls):
        discovered_official_urls.update(d)

    verification_index = collect_additional_verification_index(since_dt=since_dt, now_ist=now_ist)
    total_new_headlines = h_count + i_count + p_count + np_count

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")
    client = genai.Client(api_key=api_key)
    models_to_try = ACTIVE_GEMINI_MODELS

    def call_gemini_json(prompt_text: str):
        for model_name in models_to_try:
            for attempt in range(2):
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=prompt_text,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            temperature=0.2,
                            max_output_tokens=16384,
                        ),
                    )
                    raw_text = (response.text or "").strip()
                    if raw_text.startswith("```"):
                        raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.IGNORECASE).strip()
                    parsed = json.loads(raw_text)
                    if isinstance(parsed, list) and len(parsed) > 0:
                        return parsed
                    break
                except Exception as e:
                    err_str = str(e)
                    if "404" in err_str or "NOT_FOUND" in err_str:
                        break
                    if ("429" in err_str or "RESOURCE_EXHAUSTED" in err_str) and attempt < 1:
                        time.sleep(15 * (attempt + 1))
                    elif any(code in err_str for code in ("503", "500", "504", "UNAVAILABLE")) and attempt < 1:
                        time.sleep(5 * (attempt + 1))
                    else:
                        break
        return None

    # --- STANDARD DETAILED NOTES ---
    retained_standard_items = normalize_oversized_existing_tiles(
        retained_standard_items, call_gemini_json, max_links=3
    )
    ca_blacklist = build_previous_knowledge_digest(retained_standard_items)
    qa_blacklist = build_previous_knowledge_digest(retained_short_notes)
    lf_blacklist = build_previous_knowledge_digest(retained_long_form_items)
    pib_blacklist = build_previous_knowledge_digest(retained_pib_items)

    new_standard_final: list[dict] = []
    if (h_count + i_count + np_count) > 0:
        combined_india_src = "\n".join(filter(None, [india_news, newspaper_news]))
        ca_items = call_gemini_json(
            build_ca_prompt(
                start_date_1w, end_date, haryana_news, combined_india_src,
                target_items=min_tiles, incremental_note=incremental_prompt_note, blacklist_text=ca_blacklist,
            )
        ) or []
        new_standard_raw = []
        for item in ca_items:
            st_date = resolve_effective_event_date(item, today_str)
            if not is_within_window(st_date, start_1w_date, today_date):
                continue
            title_en = str(item.get("title", "")).strip()
            if not title_en:
                continue
            new_standard_raw.append({
                "date": st_date,
                "event_date": st_date,
                "region": "Haryana" if str(item.get("region", "")).strip().lower() == "haryana" else "India",
                "category": str(item.get("category", "General Studies")).strip(),
                "source_badge": "CA",
                "is_pib": False,
                "no_word_cap": bool(item.get("no_word_cap", False)),
                "is_haryana_roster": bool(item.get("is_haryana_roster", False)),
                "title": title_en,
                "title_hi": str(item.get("title_hi", item.get("lang_hi", ""))).strip(),
                "details": str(item.get("details", "")).strip(),
                "details_hi": str(item.get("details_hi", "")).strip(),
                "lang_hi": str(item.get("title_hi", "")).strip(),
                "_raw_official_url": str(item.get("official_source_url", "")).strip(),
                "_is_new_or_updated": True,
            })

        new_standard_raw = enrich_tiles_with_additional_facts(new_standard_raw, call_gemini_json)
        for row in new_standard_raw:
            raw_url = row.pop("_raw_official_url", "")
            cands = [raw_url] if raw_url else []
            cands.extend(match_candidate_official_urls(row["title"], discovered_official_urls))
            verified_row = attach_official_source_fields(row, candidate_urls=cands, search_if_missing=True, max_links=3)
            if not is_incomplete_tile(verified_row):
                new_standard_final.append(cross_verify_item_across_sources(verified_row, verification_index))

    merged_ca_items = merge_same_topic_tiles(
        retained_standard_items, new_standard_final, today_str, call_gemini_json, max_links=3, is_long_form=False
    )
    final_ca_items = [cross_verify_item_across_sources(t, verification_index) for t in merged_ca_items]
    final_ca_items = enforce_universal_specificity(final_ca_items, call_gemini_json, is_qa=False)
    final_ca_items = sort_latest_first(
        self_dedupe_existing_tiles(final_ca_items, today_str, call_gemini_json, max_links=3, is_long_form=False),
        today_date,
    )

    # --- Q&A (SHORT NOTES) ---
    new_short_notes: list[dict] = []
    if total_new_headlines > 0 or len(new_standard_final) > 0:
        tiles_ref = format_detailed_tiles_for_short_notes(
            new_standard_final if new_standard_final else final_ca_items, limit=85
        )
        raw_short_notes = call_gemini_json(
            build_short_notes_prompt(
                start_date_1w, end_date, haryana_news, india_news, pib_news, newspaper_news,
                detailed_reference_text=tiles_ref, target_count=min_short_notes,
                incremental_note=incremental_prompt_note, blacklist_text=qa_blacklist,
            )
        ) or []
        for sn in raw_short_notes:
            sn_date = resolve_effective_event_date(sn, today_str)
            if not is_within_window(sn_date, start_1w_date, today_date):
                continue
            sn_q = re.sub(r"\s+", " ", str(sn.get("question", "")).strip())
            sn_a = re.sub(r"\s+", " ", str(sn.get("answer", "")).strip())
            if not (sn_q and sn_a):
                continue
            add_en = normalize_additional_facts(sn.get("additional_facts", []), max_facts=2)
            add_hi = normalize_additional_facts(sn.get("additional_facts_hi", []), max_facts=2)
            raw_sn_url = str(sn.get("official_source_url", "")).strip()
            cands = [raw_sn_url] if raw_sn_url else []
            cands.extend(match_candidate_official_urls(f"{sn_q} {sn_a}", discovered_official_urls))
            sn_region = "Haryana" if str(sn.get("region", "")).strip().lower() == "haryana" else "India"
            resolved_sn_urls, _ = resolve_official_urls_for_item(
                {"question": sn_q, "answer": sn_a, "region": sn_region, "category": sn.get("category", "")},
                candidate_urls=cands, search_if_missing=False, max_links=2,
            )
            sn_record = cross_verify_item_across_sources({
                "date": sn_date,
                "event_date": sn_date,
                "region": sn_region,
                "category": str(sn.get("category", "Exam Q&A")).strip(),
                "question": sn_q,
                "question_hi": re.sub(r"\s+", " ", str(sn.get("question_hi", "")).strip()),
                "answer": sn_a,
                "answer_hi": re.sub(r"\s+", " ", str(sn.get("answer_hi", "")).strip()),
                "text": sn_q,
                "text_hi": re.sub(r"\s+", " ", str(sn.get("question_hi", "")).strip()),
                "additional_facts": add_en,
                "additional_facts_hi": add_hi,
                "_internal_official_urls": resolved_sn_urls,
                "_is_new_or_updated": True,
            }, verification_index)
            if not is_placeholder_record(sn_record):
                new_short_notes.append(sn_record)

    merged_short_notes = merge_same_topic_short_notes(retained_short_notes, new_short_notes, today_str)
    all_short_notes = backfill_short_notes_additional_facts(
        sort_latest_first(merged_short_notes, today_date),
        call_gemini_json,
    )
    all_short_notes = enforce_universal_specificity(all_short_notes, call_gemini_json, is_qa=True)
    all_short_notes = repair_missing_hindi_short_notes(all_short_notes, call_gemini_json)
    (
        short_notes_official_links, short_notes_official_urls,
        short_notes_disclaimer, short_notes_disclaimer_hi,
    ) = build_short_notes_disclaimer(all_short_notes)

    clean_short_notes = [
        {
            "date": sn.get("event_date") or sn.get("date", today_str),
            "event_date": sn.get("event_date") or sn.get("date", today_str),
            "region": sn.get("region", "India"),
            "category": sn.get("category", "Exam Q&A"),
            "question": sn.get("question", ""),
            "question_hi": sn.get("question_hi", ""),
            "answer": sn.get("answer", ""),
            "answer_hi": sn.get("answer_hi", ""),
            "text": sn.get("question", ""),
            "text_hi": sn.get("question_hi", ""),
            "additional_facts": (sn.get("additional_facts") or [])[:2],
            "additional_facts_hi": (sn.get("additional_facts_hi") or [])[:2],
            "verified_sources": sn.get("verified_sources", []),
            "cross_verified": bool(sn.get("cross_verified", False)),
        }
        for sn in all_short_notes
    ]

    # --- LONG FORM NOTES ---
    new_long_form_final: list[dict] = []
    if is_initial_bootstrap:
        haryana_lf_src, h30_urls, _ = get_combined_rss(haryana_queries, window_days=30, max_per_query=95)
        india_lf_src, i30_urls, _ = get_combined_rss(india_queries, window_days=30, max_per_query=95)
        discovered_official_urls.update(h30_urls)
        discovered_official_urls.update(i30_urls)
        lf_has_headlines = True
    else:
        haryana_lf_src = haryana_news
        india_lf_src = "\n".join(filter(None, [india_news, newspaper_news]))
        lf_has_headlines = total_new_headlines > 0

    if lf_has_headlines:
        raw_long_form = call_gemini_json(
            build_long_form_prompt(
                start_date_1m, end_date, haryana_lf_src, india_lf_src, pib_news,
                incremental_note=incremental_prompt_note, blacklist_text=lf_blacklist,
            )
        ) or []
        for lf in raw_long_form:
            lf_date = resolve_effective_event_date(lf, today_str)
            if not is_within_window(lf_date, start_1m_date, today_date):
                continue
            lf_title = str(lf.get("title", "")).strip()
            if not lf_title:
                continue
            raw_lf_urls = lf.get("official_source_urls") if isinstance(lf.get("official_source_urls"), list) else []
            cands = [str(u).strip() for u in raw_lf_urls if str(u).strip()]
            cands.extend(match_candidate_official_urls(lf_title, discovered_official_urls))
            lf_record = {
                "date": lf_date,
                "event_date": lf_date,
                "region": "Haryana" if str(lf.get("region", "")).strip().lower() == "haryana" else "India",
                "category": str(lf.get("category", "In-Depth GS")).strip(),
                "source_badge": "LONG_FORM",
                "is_long_form": True,
                "title": lf_title,
                "title_hi": str(lf.get("title_hi", "")).strip(),
                "details": str(lf.get("details", "")).strip(),
                "details_hi": str(lf.get("details_hi", "")).strip(),
                "lang_hi": str(lf.get("title_hi", "")).strip(),
                "_is_new_or_updated": True,
            }
            verified_lf = attach_official_source_fields(lf_record, candidate_urls=cands, search_if_missing=True, max_links=3)
            if not is_incomplete_tile(verified_lf):
                new_long_form_final.append(cross_verify_item_across_sources(verified_lf, verification_index))

    merged_lf_items = merge_same_topic_tiles(
        retained_long_form_items, new_long_form_final, today_str, call_gemini_json, max_links=3, is_long_form=True
    )
    final_long_form_items = [cross_verify_item_across_sources(t, verification_index) for t in merged_lf_items]
    final_long_form_items = enforce_universal_specificity(final_long_form_items, call_gemini_json, is_qa=False)
    final_long_form_items = sort_latest_first(
        self_dedupe_existing_tiles(final_long_form_items, today_str, call_gemini_json, max_links=3, is_long_form=True),
        today_date,
    )

    # --- PIB TILES ---
    retained_pib_items = normalize_oversized_existing_tiles(
        retained_pib_items, call_gemini_json, max_links=3
    )

    new_pib_final: list[dict] = []
    if p_count > 0:
        raw_pib_items = call_gemini_json(
            build_pib_prompt(
                start_date_1w, end_date, pib_news,
                incremental_note=incremental_prompt_note, blacklist_text=pib_blacklist,
            )
        ) or []
        new_pib_raw = []
        for p_item in raw_pib_items:
            p_date_str = resolve_effective_event_date(p_item, today_str)
            if not is_within_window(p_date_str, start_1w_date, today_date):
                continue
            p_title = str(p_item.get("title", "")).strip()
            if not p_title:
                continue
            new_pib_raw.append({
                "date": p_date_str,
                "event_date": p_date_str,
                "region": "Haryana" if str(p_item.get("region", "")).strip().lower() == "haryana" else "India",
                "category": str(p_item.get("category", "General Studies")).strip(),
                "source_badge": "CA",
                "is_pib": True,
                "title": p_title,
                "title_hi": str(p_item.get("title_hi", "")).strip(),
                "details": str(p_item.get("details", "")).strip(),
                "details_hi": str(p_item.get("details_hi", "")).strip(),
                "lang_hi": str(p_item.get("title_hi", "")).strip(),
                "_raw_official_url": str(p_item.get("official_source_url", "")).strip(),
                "_is_new_or_updated": True,
            })
        new_pib_raw = enrich_tiles_with_additional_facts(new_pib_raw, call_gemini_json)
        for p_row in new_pib_raw:
            raw_url = p_row.pop("_raw_official_url", "")
            p_cands = [raw_url, "https://pib.gov.in/"] if raw_url else ["https://pib.gov.in/"]
            p_cands.extend(match_candidate_official_urls(p_row["title"], discovered_official_urls))
            verified_pib = attach_official_source_fields(p_row, candidate_urls=p_cands, search_if_missing=True, max_links=3)
            if not is_incomplete_tile(verified_pib):
                new_pib_final.append(cross_verify_item_across_sources(verified_pib, verification_index))

    merged_pib_items = merge_same_topic_tiles(
        retained_pib_items, new_pib_final, today_str, call_gemini_json, max_links=3, is_long_form=False
    )
    final_pib_items = [cross_verify_item_across_sources(t, verification_index) for t in merged_pib_items]
    final_pib_items = enforce_universal_specificity(final_pib_items, call_gemini_json, is_qa=False)
    final_pib_items = sort_latest_first(
        self_dedupe_existing_tiles(final_pib_items, today_str, call_gemini_json, max_links=3, is_long_form=False),
        today_date,
    )

    # Selective Google Search ONLY for important list topics (postings, sports medals, awards, budgets)
    final_ca_items = enrich_no_cap_rosters_with_search(
        final_ca_items, client, models_to_try, force_recheck=False, max_search_calls=5
    )
    final_long_form_items = enrich_no_cap_rosters_with_search(
        final_long_form_items, client, models_to_try, force_recheck=False, max_search_calls=3
    )

    final_ca_items = [ensure_event_date_key_point(t, today_str) for t in final_ca_items]
    final_long_form_items = [ensure_event_date_key_point(t, today_str) for t in final_long_form_items]
    final_pib_items = [ensure_event_date_key_point(t, today_str) for t in final_pib_items]

    final_ca_items = sanitize_pib_records(final_ca_items)
    final_long_form_items = sanitize_pib_records(final_long_form_items)
    final_pib_items = sanitize_pib_records(final_pib_items)

    final_ca_items = strip_internal_flags(final_ca_items)
    final_long_form_items = strip_internal_flags(final_long_form_items)
    final_pib_items = strip_internal_flags(final_pib_items)

    short_notes_window_label = f"{start_date_1w} to {end_date}"
    long_form_window_label = f"{start_date_1m} to {end_date}"
    now_iso_ist = now_ist.isoformat()
    now_display_ist = now_ist.strftime("%d %b %Y, %I:%M %p IST")

    ca_output = {
        "last_successful_run_ist": now_iso_ist,
        "last_updated_ist": now_display_ist,
        "incremental_lookback_hours": lookback_hours if (not is_initial_bootstrap and lookback_hours) else 168,
        "window": short_notes_window_label,
        "short_notes_window": short_notes_window_label,
        "long_form_window": long_form_window_label,
        "pib_window": short_notes_window_label,
        "short_notes_mode": "qa",
        "short_notes_description": f"1-Week Exam Q&A ({short_notes_window_label}): Tap 'A' beside the language toggle to show or hide answers & additional facts.",
        "short_notes_description_hi": f"1-सप्ताह परीक्षा प्रश्न-उत्तर ({short_notes_window_label}): उत्तर और अतिरिक्त तथ्य देखने या छिपाने के लिए भाषा टॉगल के पास 'A' बटन दबाएँ।",
        "minimum_count": min_tiles,
        "minimum_short_notes_count": min_short_notes,
        "short_notes_count": len(clean_short_notes),
        "total_count": len(final_ca_items),
        "long_form_count": len(final_long_form_items),
        "pib_count": len(final_pib_items),
        "short_notes_official_links": short_notes_official_links,
        "short_notes_official_urls": short_notes_official_urls,
        "short_notes_disclaimer": short_notes_disclaimer,
        "short_notes_disclaimer_hi": short_notes_disclaimer_hi,
        "short_notes": clean_short_notes,
        "items": final_ca_items,
        "long_form_items": final_long_form_items,
        "pib_items": final_pib_items,
    }

    with open("c_affairs.json", "w", encoding="utf-8") as f:
        json.dump(ca_output, f, ensure_ascii=False, indent=2)

    with open("pib.json", "w", encoding="utf-8") as f:
        json.dump({
            "last_successful_run_ist": now_iso_ist,
            "last_updated_ist": now_display_ist,
            "window": short_notes_window_label,
            "total_count": len(final_pib_items),
            "items": final_pib_items,
        }, f, ensure_ascii=False, indent=2)

    ca_stats = summarize_verification(final_ca_items)
    lf_stats = summarize_verification(final_long_form_items)
    pib_stats = summarize_verification(final_pib_items)

    print(
        f"Mode={'BOOTSTRAP' if is_initial_bootstrap else 'INCREMENTAL'} | "
        f"Saved {len(clean_short_notes)} Q&A items, "
        f"{len(final_ca_items)} Detailed CA tiles (verified links: {ca_stats['verified']}/{ca_stats['total']}, cross-verified: {ca_stats['cross_verified']}), "
        f"{len(final_long_form_items)} Long Form tiles ({long_form_window_label}, verified links: {lf_stats['verified']}/{lf_stats['total']}, cross-verified: {lf_stats['cross_verified']}), "
        f"{len(final_pib_items)} PIB tiles (verified links: {pib_stats['verified']}/{pib_stats['total']}, cross-verified: {pib_stats['cross_verified']})."
    )


def repair_existing_json_rosters(path: str = "c_affairs.json") -> None:
    data = load_existing_json(path)
    if not data:
        print(f"No JSON found at {path}")
        return
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")
    client = genai.Client(api_key=api_key)
    models_to_try = ACTIVE_GEMINI_MODELS

    items = enrich_no_cap_rosters_with_search(data.get("items") or [], client, models_to_try, force_recheck=True, max_search_calls=5)
    lf_items = enrich_no_cap_rosters_with_search(data.get("long_form_items") or [], client, models_to_try, force_recheck=True, max_search_calls=3)
    pib_items = enrich_no_cap_rosters_with_search(data.get("pib_items") or [], client, models_to_try, force_recheck=True, max_search_calls=2)

    data["items"] = sanitize_pib_records(items)
    data["long_form_items"] = sanitize_pib_records(lf_items)
    data["pib_items"] = sanitize_pib_records(pib_items)
    data["total_count"] = len(data["items"])
    data["long_form_count"] = len(data["long_form_items"])
    data["pib_count"] = len(data["pib_items"])

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Repaired rosters in {path}")


if __name__ == "__main__":
    import sys
    if "--repair-rosters" in sys.argv:
        repair_existing_json_rosters("c_affairs.json")
    else:
        main()
