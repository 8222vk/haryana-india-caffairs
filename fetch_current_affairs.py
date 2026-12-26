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

INTERNAL_STAT_RSS_QUERIES = [
    "MoSPI CPI IIP GDP GSDP release India",
    "RBI bulletin monetary policy liquidity inflation India",
    "Haryana Economic Survey Statistical Abstract GSDP",
    "India agricultural production MSP trade export statistics",
    "India health education survey census report SRS NFHS",
    "NITI Aayog index ranking report Haryana India",
]

OFFICIAL_DOMAINS = (
    ".gov.in", ".nic.in", ".ac.in", ".org.in", ".res.in",
    "pib.gov.in", "myscheme.gov.in", "india.gov.in", "haryana.gov.in",
    "prharyana.gov.in", "csharyana.gov.in", "haryanaassembly.gov.in",
    "haryanahealth.gov.in", "socialjusticehry.gov.in", "hsrlm.gov.in",
    "agriwelfare.gov.in", "agristack.gov.in", "mohfw.gov.in", "moef.gov.in",
    "moes.gov.in", "mines.gov.in", "gsi.gov.in", "zsi.gov.in", "bsip.res.in",
    "asi.nic.in", "caqm.nic.in", "education.gov.in", "yas.gov.in", "rural.nic.in",
    "labour.gov.in", "commerce.gov.in", "mod.gov.in", "rbi.org.in",
    "indiacode.nic.in", "legislative.gov.in", "sansad.in", "mea.gov.in",
    "highcourtchd.gov.in", "delhihighcourt.nic.in", "greentribunal.gov.in",
    "upsc.gov.in", "upsconline.nic.in", "ssc.gov.in", "hssc.gov.in",
    "hpsc.gov.in", "hbse.gov.in", "ibps.in", "nta.ac.in", "indiapost.gov.in",
    "indianrailways.gov.in", "dsssb.delhi.gov.in", "sssc.uk.gov.in",
    "isro.gov.in", "drdo.gov.in", "niti.gov.in", "sebi.gov.in", "epfindia.gov.in",
    "uidai.gov.in", "censusindia.gov.in", "mha.gov.in", "mof.gov.in",
    "indiabudget.gov.in", "nhai.gov.in", "dst.gov.in", "meity.gov.in",
    "ayush.gov.in", "icmr.gov.in", "csir.res.in", "icar.org.in", "nddb.coop",
    "apeda.gov.in", "kheloindia.gov.in", "sportsauthorityofindia.nic.in",
    "padmaawards.gov.in", "sahitya-akademi.gov.in", "mospi.gov.in",
    "esankhyiki.mospi.gov.in", "esaharyana.gov.in",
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

MAX_DETAILED_BULLETS = 4
MAX_WORDS_PER_EN_BULLET = 42
MAX_WORDS_PER_HI_BULLET = 45
MAX_TOTAL_EN_WORDS = 165
MAX_TOTAL_HI_WORDS = 185
MAX_ADDITIONAL_FACTS = 3

DEAD_OFFICIAL_HOSTS = ("dbtindia.gov.in", "main.sci.gov.in")

PLACEHOLDER_MARKERS = (
    "no eligible event", "no new event", "no press release", "requested time window",
    "no events found", "कोई योग्य घटना नहीं", "निर्धारित समय सीमा के लिए", "कोई नई घटना नहीं",
)

ACTIVE_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
]

_URL_VERIFY_CACHE: dict[str, str] = {}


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
    """Extract an explicit event date mentioned inside details (e.g., '24 December 2026' or '24 Dec 2026')."""
    if not text:
        return None
    m = re.search(
        r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d{2})\b",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        return parse_dd_mmm_yyyy(m.group(1))
    return None


def resolve_effective_event_date(record: dict, fallback_date: str) -> str:
    """Prefer explicit event date inside details/event_date over publish/run date."""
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


def has_material_new_info(existing_item: dict, new_item: dict) -> bool:
    """Return True ONLY if new_item adds genuinely new numbers, names, or facts not already in existing_item."""
    ex_text = " ".join([
        str(existing_item.get("title", "")),
        str(existing_item.get("question", "")),
        str(existing_item.get("answer", "")),
        str(existing_item.get("details", "")),
    ])
    nw_text = " ".join([
        str(new_item.get("title", "")),
        str(new_item.get("question", "")),
        str(new_item.get("answer", "")),
        str(new_item.get("details", "")),
    ])

    ex_tokens = topic_tokens(ex_text)
    nw_tokens = topic_tokens(nw_text)
    if not nw_tokens:
        return False

    novel_tokens = nw_tokens - ex_tokens
    novel_nums = extract_numbers_set(nw_text) - extract_numbers_set(ex_text)

    # Require either at least 3 novel content tokens or at least 1 novel numeric metric
    return len(novel_tokens) >= 3 or len(novel_nums) >= 1


def is_candidate_same_topic(title_a: str, title_b: str, details_a: str = "", details_b: str = "") -> bool:
    ta = topic_tokens(title_a)
    tb = topic_tokens(title_b)
    if not ta or not tb:
        return False
    common = ta & tb
    smaller = min(len(ta), len(tb))
    if len(common) >= 2 and (len(common) / max(1, smaller)) >= 0.45:
        return True
    if len(common) >= 2:
        da = topic_tokens(f"{title_a} {details_a[:180]}")
        db = topic_tokens(f"{title_b} {details_b[:180]}")
        if len(da & db) >= 6:
            return True
    return False


def strip_official_line(details_text: str) -> str:
    text = (details_text or "").strip()
    return re.split(r"\n•\s*(?:Official Website|आधिकारिक वेबसाइट)\s*:", text, maxsplit=1)[0].strip()


def strip_official_and_additional(details_text: str) -> str:
    text = strip_official_line(details_text)
    return re.split(
        r"\n•\s*(?:Additional\s*Facts?|अतिरिक्त\s*तथ्य)\s*:",
        text, maxsplit=1, flags=re.IGNORECASE,
    )[0].strip()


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
    if tile.get("no_word_cap") or tile.get("is_long_form") or tile.get("is_haryana_roster"):
        return True
    blob = " ".join([
        str(tile.get("title", "")), str(tile.get("title_hi", "")),
        str(tile.get("category", "")), str(tile.get("details", "")),
    ]).lower()
    return any(k in blob for k in NO_CAP_KEYWORDS)


def is_tile_oversized_or_dirty(tile: dict) -> bool:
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
        return f"www.{host}" if (host and not host.startswith("www.") and host.count(".") >= 1) else host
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


def resolve_working_official_url(url: str, timeout: int = 6, retries: int = 1, allow_403_waf: bool = False) -> str:
    norm = normalize_url(url)
    if not is_official_url(norm):
        return ""
    host = (urllib.parse.urlparse(norm).netloc or "").lower().split(":")[0]
    if not has_dns_record(host):
        return ""
    cache_key = f"{norm}|waf={int(allow_403_waf)}"
    if cache_key in _URL_VERIFY_CACHE:
        return _URL_VERIFY_CACHE[cache_key]
    candidates = [norm] + (["http://" + norm[len("https://"):]] if norm.startswith("https://") else [])
    for probe_url in candidates:
        for attempt in range(retries + 1):
            try:
                resp = requests.get(probe_url, headers=HEADERS, timeout=timeout, allow_redirects=True, stream=True)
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
    add = lambda u: portals.append(u) if (u and u not in portals) else None
    if "pib" in text or item.get("is_pib"):
        add("https://pib.gov.in/")
    if any(k in text for k in ["khelo india", "sports", "olympic", "medal", "championship"]):
        add("https://yas.gov.in/")
    if any(k in text for k in ["reshuffle", "transfer", "posting", "ips", "ias", "dgp", "haryana"]):
        add("https://csharyana.gov.in/")
        add("https://haryana.gov.in/")
    if any(k in text for k in ["rbi", "monetary policy", "banking", "inflation"]):
        add("https://www.rbi.org.in/")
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
            feed = feedparser.parse(f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en")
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


def collect_additional_verification_index(since_dt=None, now_ist=None) -> dict[str, list[str]]:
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
            for tok in topic_tokens(f"{title} {summary[:160]}"):
                bucket = index.setdefault(tok, [])
                if source_name not in bucket:
                    bucket.append(source_name)
    return index


def cross_verify_item_across_sources(item: dict, verification_index: dict[str, list[str]]) -> dict:
    updated = dict(item)
    tokens = topic_tokens(" ".join([
        str(updated.get("title", "")), str(updated.get("question", "")),
        str(updated.get("answer", "")), str(updated.get("details", ""))[:240],
    ]))
    source_hits: dict[str, int] = {}
    for tok in tokens:
        for src in verification_index.get(tok, []):
            source_hits[src] = source_hits.get(src, 0) + 1
    corroborating = [src for src, hits in sorted(source_hits.items(), key=lambda x: (-x[1], x[0])) if hits >= 2][:4]
    updated["verified_sources"] = corroborating
    updated["source_verification_count"] = len(corroborating)
    updated["cross_verified"] = len(corroborating) >= 2
    return updated


def append_official_websites_to_details(details_text: str, urls: list[str], heading_label: str, max_links: int = 3) -> str:
    base = strip_official_line(details_text)
    clean_urls = [u for u in (normalize_url(x) for x in (urls or [])[:max_links]) if u]
    if not clean_urls:
        return base
    line = f"• {heading_label}: {', '.join(clean_urls)}"
    return f"{base}\n{line}" if base else line


def resolve_official_urls_for_item(item: dict, candidate_urls=None, search_if_missing: bool = False, max_links: int = 3):
    pool = list(candidate_urls) if isinstance(candidate_urls, list) else []
    for key in ("official_source_url", "official_url", "source_url"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            pool.append(val.strip())
    chosen_urls, seen_domains, direct_verified = [], set(), False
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


def attach_official_source_fields(item: dict, candidate_urls=None, search_if_missing: bool = False, max_links: int = 3) -> dict:
    updated = dict(item)
    chosen_urls, direct_verified = resolve_official_urls_for_item(
        updated, candidate_urls=candidate_urls, search_if_missing=search_if_missing, max_links=max_links
    )
    primary_url = chosen_urls[0] if chosen_urls else "https://www.india.gov.in/"
    primary_domain = get_domain_label(primary_url)
    updated.update({
        "official_source_url": primary_url,
        "official_source_domain": primary_domain,
        "official_source_urls": chosen_urls,
        "official_source_domains": [get_domain_label(u) for u in chosen_urls],
        "official_source_links": [{"domain": get_domain_label(u), "label": format_display_site(u), "url": u} for u in chosen_urls],
        "official_source_verified": True,
        "official_source_mode": "verified_direct" if direct_verified else "verified_portal_set",
        "official_source_label": f"Official Website: {', '.join(chosen_urls)}",
        "official_source_label_hi": f"आधिकारिक वेबसाइट: {', '.join(chosen_urls)}",
        "details": append_official_websites_to_details(updated.get("details", ""), chosen_urls, "Official Website", max_links=max_links),
        "details_hi": append_official_websites_to_details(updated.get("details_hi", ""), chosen_urls, "आधिकारिक वेबसाइट", max_links=max_links),
    })
    return updated


def get_direct_newspaper_rss(max_per_feed: int = 35, since_dt=None, now_ist=None):
    seen_titles, items, discovered_official_urls = set(), [], {}
    for source_name, feed_url in DIRECT_NEWS_RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
        except Exception:
            continue
        for entry in feed.entries[:max_per_feed]:
            if since_dt is not None and now_ist is not None and not rss_entry_in_since_dt(entry, since_dt, now_ist):
                continue
            raw_title = (entry.get("title") or "").strip()
            clean_key = raw_title.rsplit(" - ", 1)[0].lower().strip()
            if raw_title and clean_key not in seen_titles:
                seen_titles.add(clean_key)
                pub_date = (entry.get("published") or entry.get("updated") or "").strip()
                summary = BeautifulSoup(entry.get("summary") or entry.get("description") or "", "html.parser").get_text(" ", strip=True)[:260]
                items.append(f"- [{source_name} | {pub_date}] {raw_title} | Context: {summary}")
                entry_link = (entry.get("link") or "").strip()
                if is_official_url(entry_link):
                    discovered_official_urls.setdefault(clean_key, []).append(normalize_url(entry_link))
    return ("\n".join(items) if items else ""), discovered_official_urls, len(items)


def get_combined_rss(queries: list[str], window_days: int = 8, max_per_query: int = 95, since_dt=None, now_ist=None):
    seen_titles, items, discovered_official_urls = set(), [], {}
    effective_days = 1 if since_dt is not None else window_days
    for q in queries:
        encoded_q = urllib.parse.quote(f"{q} when:{effective_days}d")
        try:
            feed = feedparser.parse(f"https://news.google.com/rss/search?q={encoded_q}&hl=en-IN&gl=IN&ceid=IN:en")
        except Exception:
            continue
        for entry in feed.entries[:max_per_query]:
            if since_dt is not None and now_ist is not None and not rss_entry_in_since_dt(entry, since_dt, now_ist):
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
                for a in BeautifulSoup(raw_summary, "html.parser").find_all("a", href=True):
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
    """Sort strictly by EVENT date descending — never float unchanged old events to the top."""
    return sorted(
        records,
        key=lambda r: (
            parse_dd_mmm_yyyy(r.get("event_date") or r.get("date", "")) or fallback_date,
            1 if r.get("_is_new_or_updated") else 0,
        ),
        reverse=True,
    )


def normalize_additional_facts(raw_facts, max_facts: int = MAX_ADDITIONAL_FACTS) -> list[str]:
    if not isinstance(raw_facts, list):
        return []
    cleaned, seen = [], set()
    for fact in raw_facts:
        text = str(fact).strip()
        if not text:
            continue
        text = re.sub(r"^(?:[•➤\s]+)?(?:Additional\s*(?:Facts?|Points?)|अतिरिक्त\s*(?:तथ्य|बिंदु))\s*:?\s*", "", text, flags=re.IGNORECASE).strip()
        text = re.sub(r"^[•➤\-\*]+\s*", "", text).strip()
        key = make_dedupe_key(text)
        if text and key not in seen:
            seen.add(key)
            cleaned.append(text)
        if len(cleaned) >= max_facts:
            break
    return cleaned


def filter_non_repeating_facts(details_text: str, facts_list: list[str], overlap_threshold: float = 0.55) -> list[str]:
    base_body = strip_official_and_additional(details_text)
    base_tokens = topic_tokens(base_body)
    base_nums = extract_numbers_set(base_body)
    kept = []
    for fact in facts_list:
        f_tokens = topic_tokens(fact)
        f_nums = extract_numbers_set(fact)
        if not f_tokens:
            continue
        overlap_ratio = len(f_tokens & base_tokens) / max(1, len(f_tokens))
        has_new_number = bool(f_nums - base_nums)
        if overlap_ratio >= overlap_threshold and not has_new_number:
            continue
        kept.append(fact)
    return kept


def append_additional_facts_to_details(details_text: str, facts_list: list[str], heading_label: str, max_facts: int = MAX_ADDITIONAL_FACTS) -> str:
    base = strip_official_and_additional(details_text)
    trimmed = (facts_list or [])[:max_facts]
    if not trimmed:
        return base
    block = "\n".join([f"• {heading_label}:"] + [f"➤ {fact}" for fact in trimmed])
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
        t_copy = dict(tile)
        t_copy["additional_facts"] = filter_non_repeating_facts(body_en, existing_facts_en)[:MAX_ADDITIONAL_FACTS]
        t_copy["additional_facts_hi"] = filter_non_repeating_facts(body_hi, existing_facts_hi)[:MAX_ADDITIONAL_FACTS]
        t_copy["details"] = append_additional_facts_to_details(body_en, t_copy["additional_facts"], "Additional Facts", MAX_ADDITIONAL_FACTS)
        t_copy["details_hi"] = append_additional_facts_to_details(body_hi, t_copy["additional_facts_hi"], "अतिरिक्त तथ्य", MAX_ADDITIONAL_FACTS)
        result.append(attach_official_source_fields(t_copy, candidate_urls=t_copy.get("official_source_urls"), search_if_missing=False, max_links=max_links))
    return result


def merge_same_topic_tiles(
    existing_tiles: list[dict], new_tiles: list[dict], today_str: str,
    call_gemini_fn, max_links: int = 3, is_long_form: bool = False,
) -> list[dict]:
    working_existing = [dict(t) for t in existing_tiles]
    untouched_new: list[dict] = []

    for new_t in new_tiles:
        match_idx = -1
        for idx, ex_t in enumerate(working_existing):
            if ex_t.get("region") != new_t.get("region"):
                continue
            if is_candidate_same_topic(
                ex_t.get("title", ""), new_t.get("title", ""),
                ex_t.get("details", ""), new_t.get("details", ""),
            ):
                match_idx = idx
                break

        if match_idx == -1:
            untouched_new.append(new_t)
            continue

        prev_t = working_existing[match_idx]
        # Skip merge & re-churn if there is no material new information
        if not has_material_new_info(prev_t, new_t):
            continue

        preserved_event_date = resolve_effective_event_date(prev_t, resolve_effective_event_date(new_t, today_str))
        length_rule = (
            "Write an exhaustive, multi-category Long Form note with NO upper word limit."
            if is_long_form
            else (
                "Keep the exact 4-bullet Standard Notes structure (~110–145 words total). "
                "Return AT MOST 3 brand-new items in 'additional_facts' and 'additional_facts_hi' that do NOT repeat facts in 'details'."
            )
        )
        merge_prompt = f"""
Merge two Current Affairs tiles about the SAME topic into ONE unified tile.
Preserve ALL previously confirmed officers/players/medals AND add only genuinely new facts.
{length_rule}

PREVIOUS TILE:
{json.dumps({"title": prev_t.get("title", ""), "title_hi": prev_t.get("title_hi", ""), "details": strip_official_and_additional(prev_t.get("details", "")), "details_hi": strip_official_and_additional(prev_t.get("details_hi", ""))}, ensure_ascii=False)}

NEW TILE:
{json.dumps({"title": new_t.get("title", ""), "title_hi": new_t.get("title_hi", ""), "details": strip_official_and_additional(new_t.get("details", "")), "details_hi": strip_official_and_additional(new_t.get("details_hi", ""))}, ensure_ascii=False)}

Return ONLY a valid JSON array with 1 object.
"""
        res = call_gemini_fn(merge_prompt) or []
        if res and isinstance(res[0], dict):
            merged_raw = res[0]
            combined_urls = list(dict.fromkeys((prev_t.get("official_source_urls") or []) + (new_t.get("official_source_urls") or [])))
            det_en = strip_official_and_additional(str(merged_raw.get("details", "")).strip() or new_t.get("details", ""))
            det_hi = strip_official_and_additional(str(merged_raw.get("details_hi", "")).strip() or new_t.get("details_hi", ""))
            add_en = filter_non_repeating_facts(det_en, normalize_additional_facts(merged_raw.get("additional_facts", []), MAX_ADDITIONAL_FACTS))[:MAX_ADDITIONAL_FACTS]
            add_hi = filter_non_repeating_facts(det_hi, normalize_additional_facts(merged_raw.get("additional_facts_hi", []), MAX_ADDITIONAL_FACTS))[:MAX_ADDITIONAL_FACTS]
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
                "last_seen_published_date": today_str,
                "title": str(merged_raw.get("title", prev_t.get("title", ""))).strip(),
                "title_hi": str(merged_raw.get("title_hi", prev_t.get("title_hi", ""))).strip(),
                "lang_hi": str(merged_raw.get("title_hi", prev_t.get("title_hi", ""))).strip(),
                "details": det_en,
                "details_hi": det_hi,
                "additional_facts": add_en,
                "additional_facts_hi": add_hi,
                "merged_updated": True,
                "_is_new_or_updated": True,
            })
            working_existing[match_idx] = attach_official_source_fields(merged_tile, candidate_urls=combined_urls, search_if_missing=False, max_links=max_links)

    return working_existing + untouched_new


def self_dedupe_existing_tiles(tiles: list[dict], today_str: str, call_gemini_fn, max_links: int = 3, is_long_form: bool = False) -> list[dict]:
    cleaned: list[dict] = []
    for tile in tiles:
        cleaned = merge_same_topic_tiles(cleaned, [tile], today_str, call_gemini_fn, max_links=max_links, is_long_form=is_long_form)
    return cleaned


def merge_same_topic_short_notes(existing_notes: list[dict], new_notes: list[dict], today_str: str) -> list[dict]:
    """Keep existing Q&A items untouched unless new_notes adds materially new facts; preserve original event date."""
    working = [dict(n) for n in existing_notes]
    for nn in new_notes:
        match_idx = -1
        for idx, ex in enumerate(working):
            if ex.get("region") != nn.get("region"):
                continue
            if is_candidate_same_topic(ex.get("question", ""), nn.get("question", ""), ex.get("answer", ""), nn.get("answer", "")):
                match_idx = idx
                break
        if match_idx != -1:
            ex = working[match_idx]
            if not has_material_new_info(ex, nn):
                continue
            preserved_event_date = resolve_effective_event_date(ex, resolve_effective_event_date(nn, today_str))
            updated = dict(ex)
            updated.update({
                "date": preserved_event_date,
                "event_date": preserved_event_date,
                "additional_facts": normalize_additional_facts((nn.get("additional_facts") or []) + (ex.get("additional_facts") or []), max_facts=2),
                "additional_facts_hi": normalize_additional_facts((nn.get("additional_facts_hi") or []) + (ex.get("additional_facts_hi") or []), max_facts=2),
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
    updated = [dict(sn) for sn in short_notes]
    for start in range(0, len(missing), 25):
        chunk = missing[start:start + 25]
        payload = [{"idx": idx, "question": sn.get("question", ""), "answer": sn.get("answer", "")} for idx, sn in chunk]
        prompt = f'Provide UP TO 2 non-repeating exam facts in "additional_facts" and "additional_facts_hi". JSON array only:\n{json.dumps(payload, ensure_ascii=False)}'
        res = call_gemini_fn(prompt) or []
        for entry in res:
            if isinstance(entry, dict) and "idx" in entry and 0 <= entry["idx"] < len(updated):
                updated[entry["idx"]]["additional_facts"] = normalize_additional_facts(entry.get("additional_facts", []), max_facts=2)
                updated[entry["idx"]]["additional_facts_hi"] = normalize_additional_facts(entry.get("additional_facts_hi", []), max_facts=2)
    return updated


def enrich_tiles_with_additional_facts(tiles: list[dict], call_gemini_fn) -> list[dict]:
    if not tiles:
        return tiles
    facts_by_idx = {}
    for start_idx in range(0, len(tiles), 30):
        chunk = tiles[start_idx:start_idx + 30]
        payload = [
            {"idx": start_idx + i, "title": t.get("title", ""), "title_hi": t.get("title_hi", ""), "details": strip_official_and_additional(t.get("details", "")), "details_hi": strip_official_and_additional(t.get("details_hi", ""))}
            for i, t in enumerate(chunk)
        ]
        prompt = f'Return UP TO 3 brand-new, non-repeating facts per tile (do NOT repeat numbers/dates/facts already in details). JSON array only:\n{json.dumps(payload, ensure_ascii=False)}'
        res = call_gemini_fn(prompt) or []
        for entry in res:
            if isinstance(entry, dict) and "idx" in entry:
                facts_by_idx[entry["idx"]] = {
                    "en": normalize_additional_facts(entry.get("additional_facts", []), MAX_ADDITIONAL_FACTS),
                    "hi": normalize_additional_facts(entry.get("additional_facts_hi", []), MAX_ADDITIONAL_FACTS),
                }
    updated_tiles = []
    for idx, tile in enumerate(tiles):
        tile_copy = dict(tile)
        found = facts_by_idx.get(idx, {"en": [], "hi": []})
        facts_en = filter_non_repeating_facts(tile_copy.get("details", ""), found["en"])[:MAX_ADDITIONAL_FACTS]
        facts_hi = filter_non_repeating_facts(tile_copy.get("details_hi", ""), found["hi"])[:MAX_ADDITIONAL_FACTS]
        tile_copy["additional_facts"] = facts_en
        tile_copy["additional_facts_hi"] = facts_hi
        tile_copy["details"] = append_additional_facts_to_details(tile_copy.get("details", ""), facts_en, "Additional Facts", MAX_ADDITIONAL_FACTS)
        tile_copy["details_hi"] = append_additional_facts_to_details(tile_copy.get("details_hi", ""), facts_hi, "अतिरिक्त तथ्य", MAX_ADDITIONAL_FACTS)
        updated_tiles.append(tile_copy)
    return updated_tiles


def needs_universal_specificity(record: dict) -> bool:
    blob = " ".join(str(record.get(k, "")) for k in ("title", "title_hi", "question", "question_hi", "answer", "answer_hi", "details", "details_hi")).lower()
    if any(k in blob for k in SPECIFICITY_PATTERNS["appointment"]):
        if "narayanan" in blob or "नारायणन" in blob:
            return "youth empowerment" not in blob and "युवा सशक्तिकरण" not in blob
        if "rakesh gupta" in blob or "राकेश गुप्ता" in blob:
            return "finance" not in blob and "वित्त" not in blob and "health" not in blob
    return False


def enforce_universal_specificity(records: list[dict], call_gemini_fn, is_qa: bool = False) -> list[dict]:
    targets = [(i, r) for i, r in enumerate(records) if r.get("_is_new_or_updated") and needs_universal_specificity(r)]
    if not targets:
        return records
    updated = [dict(r) for r in records]
    payload = [{"idx": i, "title": r.get("title", ""), "question": r.get("question", ""), "answer": r.get("answer", ""), "details": r.get("details", "")} for i, r in targets[:20]]
    res = call_gemini_fn(f'Add exact designations/departments/cadres without changing dates. JSON array only:\n{json.dumps(payload, ensure_ascii=False)}') or []
    for entry in res:
        if isinstance(entry, dict) and isinstance(entry.get("idx"), int) and 0 <= entry["idx"] < len(updated):
            for k in ("question", "question_hi", "answer", "answer_hi", "title", "title_hi", "details", "details_hi"):
                if entry.get(k):
                    updated[entry["idx"]][k] = entry[k]
    return updated


def ensure_event_date_key_point(record: dict, fallback_date: str) -> dict:
    updated = dict(record)
    ev_date = resolve_effective_event_date(updated, fallback_date)
    updated["date"] = ev_date
    updated["event_date"] = ev_date
    return updated


DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")


def has_hindi_text(text: str) -> bool:
    return bool(text and len(DEVANAGARI_RE.findall(text)) >= 3)


def repair_missing_hindi_short_notes(short_notes: list[dict], call_gemini_fn) -> list[dict]:
    targets = [(idx, sn) for idx, sn in enumerate(short_notes) if (sn.get("question") and not has_hindi_text(sn.get("question_hi", ""))) or (sn.get("answer") and not has_hindi_text(sn.get("answer_hi", "")))]
    if not targets:
        return short_notes
    updated = [dict(sn) for sn in short_notes]
    payload = [{"idx": idx, "question": sn.get("question", ""), "answer": sn.get("answer", "")} for idx, sn in targets[:15]]
    res = call_gemini_fn(f'Translate missing Hindi Q&A fields. JSON array only:\n{json.dumps(payload, ensure_ascii=False)}') or []
    for entry in res:
        if isinstance(entry, dict) and isinstance(entry.get("idx"), int) and 0 <= entry["idx"] < len(updated):
            if has_hindi_text(str(entry.get("question_hi", ""))):
                updated[entry["idx"]]["question_hi"] = str(entry["question_hi"]).strip()
                updated[entry["idx"]]["text_hi"] = updated[entry["idx"]]["question_hi"]
            if has_hindi_text(str(entry.get("answer_hi", ""))):
                updated[entry["idx"]]["answer_hi"] = str(entry["answer_hi"]).strip()
    return updated


def sanitize_pib_records(records: list[dict]) -> list[dict]:
    cleaned = []
    for r in records:
        rc = dict(r)
        rc["source_badge"] = "CA"
        rc["is_pib"] = False
        if is_no_cap_tile(rc):
            rc["no_word_cap"] = True
        urls = [u for u in (rc.get("official_source_urls") or []) if get_domain_label(u) not in DEAD_OFFICIAL_HOSTS] or ["https://pib.gov.in/"]
        rc["official_source_urls"] = urls[:3]
        rc["official_source_domains"] = [get_domain_label(u) for u in urls[:3]]
        rc["official_source_links"] = [{"domain": get_domain_label(u), "label": format_display_site(u), "url": u} for u in urls[:3]]
        rc["official_source_url"] = urls[0]
        rc["official_source_domain"] = get_domain_label(urls[0])
        rc["details"] = append_official_websites_to_details(rc.get("details", ""), urls[:3], "Official Website", max_links=3)
        rc["details_hi"] = append_official_websites_to_details(rc.get("details_hi", ""), urls[:3], "आधिकारिक वेबसाइट", max_links=3)
        cleaned.append(rc)
    return cleaned


def call_gemini_grounded_json(client, models_to_try: list[str], prompt_text: str):
    grounded_text = ""
    for model_name in models_to_try:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name, contents=prompt_text,
                    config=types.GenerateContentConfig(tools=[{"google_search": {}}], temperature=0.1, max_output_tokens=16384),
                )
                txt = (response.text or "").strip()
                if txt:
                    grounded_text = txt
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
        if grounded_text:
            break
    if not grounded_text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", grounded_text.strip(), flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, list) else [parsed]
    except Exception:
        return None


ROSTER_TRIGGER_KEYWORDS = (
    "reshuffle", "transfer", "posting", "postings", "additional charge", "ias", "hcs", "ips", "ifos",
    "तबादल", "फेरबदल", "अतिरिक्त प्रभार", "medal", "medallist", "medalist", "gold", "silver", "bronze",
    "championship", "tournament", "khel mahakumbh", "पदक", "स्वर्ण", "रजत", "कांस्य", "खेल महाकुंभ",
    "padma", "award", "budget", "outlay", "पुरस्कार", "पद्म", "बजट",
)


def needs_full_roster_enrichment(tile: dict, force_recheck: bool = False) -> bool:
    if not is_no_cap_tile(tile):
        return False
    blob = " ".join(str(tile.get(k, "")) for k in ("title", "title_hi", "category")).lower()
    if not any(k in blob for k in ROSTER_TRIGGER_KEYWORDS):
        return False
    return force_recheck or not tile.get("roster_enriched")


def enrich_no_cap_rosters_with_search(tiles: list[dict], client, models_to_try: list[str], force_recheck: bool = False, max_search_calls: int = 5) -> list[dict]:
    updated_tiles, search_calls_used = [], 0
    for tile in tiles:
        if search_calls_used >= max_search_calls or not needs_full_roster_enrichment(tile, force_recheck=force_recheck):
            updated_tiles.append(tile)
            continue
        search_calls_used += 1
        existing_en = strip_official_line(tile.get("details", ""))
        existing_hi = strip_official_line(tile.get("details_hi", ""))
        prompt = f"Search for ONLY newly added officers/medals/allocations for: {tile.get('title', '')}. Preserve all existing entries:\n{existing_en}"
        res = call_gemini_grounded_json(client, models_to_try, prompt)
        t_copy = dict(tile)
        if res and isinstance(res[0], dict):
            r = res[0]
            new_det_en = str(r.get("details") or "").strip()
            new_det_hi = str(r.get("details_hi") or "").strip()
            if new_det_en and len(new_det_en.split()) >= len(existing_en.split()):
                t_copy["details"] = new_det_en
                t_copy["details_hi"] = new_det_hi or existing_hi
                t_copy["roster_enriched"] = True
                t_copy["_is_new_or_updated"] = True
        updated_tiles.append(t_copy)
        time.sleep(2)
    return updated_tiles


def strip_internal_flags(records: list[dict]) -> list[dict]:
    return [{k: v for k, v in r.items() if k != "_is_new_or_updated"} for r in records]


def build_short_notes_disclaimer(short_notes: list[dict]):
    unique_links, unique_urls, seen_hosts = [], [], set()
    for note in short_notes:
        note_urls = note.get("_internal_official_urls") or []
        for u in note_urls:
            norm = normalize_url(u)
            if norm and is_official_url(norm):
                host = get_domain_label(norm)
                if host not in seen_hosts:
                    seen_hosts.add(host)
                    unique_urls.append(norm)
                    unique_links.append({"domain": host, "label": format_display_site(host), "url": norm})
    if not unique_links:
        for default_u in ("https://pib.gov.in/", "https://www.india.gov.in/"):
            host = get_domain_label(default_u)
            unique_urls.append(default_u)
            unique_links.append({"domain": host, "label": format_display_site(host), "url": default_u})
    disclaimer_en = "Disclaimer: This is not a government app and does not represent any government body, ministry, or official authority. It is made only for educational purposes."
    disclaimer_hi = "अस्वीकरण: यह कोई सरकारी ऐप नहीं है और किसी भी सरकारी संस्था, मंत्रालय या आधिकारिक प्राधिकरण का प्रतिनिधित्व नहीं करता है। यह केवल शैक्षणिक उद्देश्य के लिए बनाया गया है।"
    return unique_links, unique_urls, disclaimer_en, disclaimer_hi


def build_short_notes_prompt(win_start, win_end, h_text, i_text, p_text, newspaper_text, detailed_reference_text="", target_count=70, incremental_note=""):
    return f"Generate ONLY genuinely new Q&A items for event dates {win_start} to {win_end}. {incremental_note}\nHaryana:\n{h_text}\nIndia:\n{i_text}\nPIB:\n{p_text}\nPapers:\n{newspaper_text}\nRef:\n{detailed_reference_text}"


def build_ca_prompt(win_start, win_end, h_text, i_text, target_items=60, incremental_note=""):
    return f"Generate ONLY genuinely new Detailed CA tiles for event dates {win_start} to {win_end}. {incremental_note}\nHaryana:\n{h_text}\nIndia:\n{i_text}"


def build_long_form_prompt(win_start, win_end, h_text, i_text, p_text, incremental_note=""):
    return f"Generate ONLY major Long Form tiles for event dates {win_start} to {win_end}. {incremental_note}\nHaryana:\n{h_text}\nIndia:\n{i_text}\nPIB:\n{p_text}"


def build_pib_prompt(win_start, win_end, p_text, incremental_note=""):
    return f"Generate ONLY new PIB tiles for event dates {win_start} to {win_end}. {incremental_note}\nPIB:\n{p_text}"


def format_detailed_tiles_for_short_notes(tiles: list[dict], limit: int = 85) -> str:
    return "\n".join(
        f"- [{t.get('date', '')} | {t.get('region', '')}] {t.get('title', '')}"
        for t in tiles[:limit]
    )


def summarize_verification(records: list[dict]) -> dict[str, int]:
    verified = sum(1 for r in records if r.get("official_source_verified"))
    cross_verified = sum(1 for r in records if r.get("cross_verified"))
    return {"verified": verified, "cross_verified": cross_verified, "fallback_or_default": len(records) - verified, "total": len(records)}


def main():
    now_ist = datetime.now(IST)
    today_date = now_ist.date()
    today_str = now_ist.strftime("%d %b %Y")
    end_date = today_str
    start_1w_date = today_date - timedelta(days=7)
    start_date_1w = start_1w_date.strftime("%d %b %Y")
    start_1m_date = today_date - timedelta(days=30)
    start_date_1m = start_1m_date.strftime("%d %b %Y")

    prev_ca_data = load_existing_json("c_affairs.json")
    prev_pib_data = load_existing_json("pib.json")

    since_dt, lookback_hours, is_initial_bootstrap = compute_incremental_since_dt(prev_ca_data, now_ist)
    incremental_prompt_note = (
        "" if is_initial_bootstrap
        else f"STRICT INCREMENTAL RULE: Only extract events published between {since_dt.strftime('%d %b %Y, %I:%M %p IST')} and {now_ist.strftime('%d %b %Y, %I:%M %p IST')}."
    )

    retained_short_notes = [
        dict(sn) for sn in prev_ca_data.get("short_notes", [])
        if isinstance(sn, dict) and sn.get("question") and not is_placeholder_record(sn)
        and is_within_window(sn.get("event_date") or sn.get("date", ""), start_1w_date, today_date)
    ]
    retained_standard_items = [
        dict(it) for it in prev_ca_data.get("items", [])
        if isinstance(it, dict) and not is_placeholder_record(it)
        and is_within_window(it.get("event_date") or it.get("date", ""), start_1w_date, today_date)
    ]
    retained_long_form_items = [
        dict(lf) for lf in prev_ca_data.get("long_form_items", [])
        if isinstance(lf, dict) and not is_placeholder_record(lf)
        and is_within_window(lf.get("event_date") or lf.get("date", ""), start_1m_date, today_date)
    ]
    prev_pib_list = prev_pib_data.get("items", []) or prev_ca_data.get("pib_items", [])
    retained_pib_items = [
        dict(pb) for pb in prev_pib_list
        if isinstance(pb, dict) and not is_placeholder_record(pb)
        and is_within_window(pb.get("event_date") or pb.get("date", ""), start_1w_date, today_date)
    ]

    haryana_queries = [
        "Haryana government scheme OR Haryana cabinet OR Nayab Singh Saini OR Haryana budget",
        "Haryana appointment OR Chief Secretary Haryana OR IPS reshuffle OR HSSC OR HPSC",
        "Haryana sports medal OR Haryana athlete OR Kurukshetra OR Gita Mahotsav",
    ]
    india_queries = [
        "India Union Cabinet scheme OR government policy",
        "RBI monetary policy OR India GDP growth OR GST collection",
        "ISRO space mission OR DRDO missile test",
        "India sports championship OR World Cup OR Asian Games medal",
    ] + INTERNAL_STAT_RSS_QUERIES
    pib_queries = ["site:pib.gov.in Press Information Bureau India"]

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
                        model=model_name, contents=prompt_text,
                        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2, max_output_tokens=16384),
                    )
                    raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (response.text or "").strip(), flags=re.IGNORECASE).strip()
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

    retained_standard_items = normalize_oversized_existing_tiles(retained_standard_items, call_gemini_json, max_links=3)

    new_standard_final: list[dict] = []
    if (h_count + i_count + np_count) > 0:
        combined_india_src = "\n".join(filter(None, [india_news, newspaper_news]))
        ca_items = call_gemini_json(build_ca_prompt(start_date_1w, end_date, haryana_news, combined_india_src, incremental_note=incremental_prompt_note)) or []
        new_standard_raw = []
        for item in ca_items:
            ev_dt = resolve_effective_event_date(item, today_str)
            if not is_within_window(ev_dt, start_1w_date, today_date):
                continue
            title_en = str(item.get("title", "")).strip()
            if not title_en:
                continue
            new_standard_raw.append({
                "date": ev_dt, "event_date": ev_dt,
                "region": "Haryana" if str(item.get("region", "")).strip().lower() == "haryana" else "India",
                "category": str(item.get("category", "General Studies")).strip(),
                "source_badge": "CA", "is_pib": False,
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
            cands = ([raw_url] if raw_url else []) + match_candidate_official_urls(row["title"], discovered_official_urls)
            verified_row = attach_official_source_fields(row, candidate_urls=cands, search_if_missing=True, max_links=3)
            if not is_placeholder_record(verified_row):
                new_standard_final.append(cross_verify_item_across_sources(verified_row, verification_index))

    merged_ca_items = merge_same_topic_tiles(retained_standard_items, new_standard_final, today_str, call_gemini_json, max_links=3, is_long_form=False)
    final_ca_items = [cross_verify_item_across_sources(t, verification_index) for t in merged_ca_items]
    final_ca_items = enforce_universal_specificity(final_ca_items, call_gemini_json, is_qa=False)
    final_ca_items = sort_latest_first(self_dedupe_existing_tiles(final_ca_items, today_str, call_gemini_json, max_links=3, is_long_form=False), today_date)

    new_short_notes: list[dict] = []
    if total_new_headlines > 0 or len(new_standard_final) > 0:
        tiles_ref = format_detailed_tiles_for_short_notes(new_standard_final if new_standard_final else final_ca_items, limit=85)
        raw_short_notes = call_gemini_json(build_short_notes_prompt(start_date_1w, end_date, haryana_news, india_news, pib_news, newspaper_news, detailed_reference_text=tiles_ref, incremental_note=incremental_prompt_note)) or []
        for sn in raw_short_notes:
            ev_dt = resolve_effective_event_date(sn, today_str)
            if not is_within_window(ev_dt, start_1w_date, today_date):
                continue
            sn_q = re.sub(r"\s+", " ", str(sn.get("question", "")).strip())
            sn_a = re.sub(r"\s+", " ", str(sn.get("answer", "")).strip())
            if not (sn_q and sn_a):
                continue
            sn_region = "Haryana" if str(sn.get("region", "")).strip().lower() == "haryana" else "India"
            resolved_sn_urls, _ = resolve_official_urls_for_item({"question": sn_q, "answer": sn_a, "region": sn_region}, search_if_missing=False, max_links=2)
            sn_record = cross_verify_item_across_sources({
                "date": ev_dt, "event_date": ev_dt, "region": sn_region,
                "category": str(sn.get("category", "Exam Q&A")).strip(),
                "question": sn_q, "question_hi": re.sub(r"\s+", " ", str(sn.get("question_hi", "")).strip()),
                "answer": sn_a, "answer_hi": re.sub(r"\s+", " ", str(sn.get("answer_hi", "")).strip()),
                "text": sn_q, "text_hi": re.sub(r"\s+", " ", str(sn.get("question_hi", "")).strip()),
                "additional_facts": normalize_additional_facts(sn.get("additional_facts", []), max_facts=2),
                "additional_facts_hi": normalize_additional_facts(sn.get("additional_facts_hi", []), max_facts=2),
                "_internal_official_urls": resolved_sn_urls, "_is_new_or_updated": True,
            }, verification_index)
            if not is_placeholder_record(sn_record):
                new_short_notes.append(sn_record)

    merged_short_notes = merge_same_topic_short_notes(retained_short_notes, new_short_notes, today_str)
    all_short_notes = backfill_short_notes_additional_facts(sort_latest_first(merged_short_notes, today_date), call_gemini_json)
    all_short_notes = enforce_universal_specificity(all_short_notes, call_gemini_json, is_qa=True)
    all_short_notes = repair_missing_hindi_short_notes(all_short_notes, call_gemini_json)
    short_notes_official_links, short_notes_official_urls, short_notes_disclaimer, short_notes_disclaimer_hi = build_short_notes_disclaimer(all_short_notes)

    clean_short_notes = [
        {
            "date": sn.get("event_date") or sn.get("date", today_str),
            "event_date": sn.get("event_date") or sn.get("date", today_str),
            "region": sn.get("region", "India"),
            "category": sn.get("category", "Exam Q&A"),
            "question": sn.get("question", ""), "question_hi": sn.get("question_hi", ""),
            "answer": sn.get("answer", ""), "answer_hi": sn.get("answer_hi", ""),
            "text": sn.get("question", ""), "text_hi": sn.get("question_hi", ""),
            "additional_facts": (sn.get("additional_facts") or [])[:2],
            "additional_facts_hi": (sn.get("additional_facts_hi") or [])[:2],
            "verified_sources": sn.get("verified_sources", []),
            "cross_verified": bool(sn.get("cross_verified", False)),
        }
        for sn in all_short_notes
    ]

    new_long_form_final: list[dict] = []
    if total_new_headlines > 0 or is_initial_bootstrap:
        raw_long_form = call_gemini_json(build_long_form_prompt(start_date_1m, end_date, haryana_news, india_news, pib_news, incremental_note=incremental_prompt_note)) or []
        for lf in raw_long_form:
            ev_dt = resolve_effective_event_date(lf, today_str)
            if not is_within_window(ev_dt, start_1m_date, today_date):
                continue
            lf_title = str(lf.get("title", "")).strip()
            if not lf_title:
                continue
            cands = (lf.get("official_source_urls") or []) + match_candidate_official_urls(lf_title, discovered_official_urls)
            verified_lf = attach_official_source_fields({
                "date": ev_dt, "event_date": ev_dt,
                "region": "Haryana" if str(lf.get("region", "")).strip().lower() == "haryana" else "India",
                "category": str(lf.get("category", "In-Depth GS")).strip(),
                "source_badge": "LONG_FORM", "is_long_form": True,
                "title": lf_title, "title_hi": str(lf.get("title_hi", "")).strip(),
                "details": str(lf.get("details", "")).strip(), "details_hi": str(lf.get("details_hi", "")).strip(),
                "lang_hi": str(lf.get("title_hi", "")).strip(), "_is_new_or_updated": True,
            }, candidate_urls=cands, search_if_missing=True, max_links=3)
            if not is_placeholder_record(verified_lf):
                new_long_form_final.append(cross_verify_item_across_sources(verified_lf, verification_index))

    merged_lf_items = merge_same_topic_tiles(retained_long_form_items, new_long_form_final, today_str, call_gemini_json, max_links=3, is_long_form=True)
    final_long_form_items = sort_latest_first(self_dedupe_existing_tiles([cross_verify_item_across_sources(t, verification_index) for t in merged_lf_items], today_str, call_gemini_json, max_links=3, is_long_form=True), today_date)

    retained_pib_items = normalize_oversized_existing_tiles(retained_pib_items, call_gemini_json, max_links=3)
    new_pib_final: list[dict] = []
    if p_count > 0:
        raw_pib_items = call_gemini_json(build_pib_prompt(start_date_1w, end_date, pib_news, incremental_note=incremental_prompt_note)) or []
        for p_item in raw_pib_items:
            ev_dt = resolve_effective_event_date(p_item, today_str)
            if not is_within_window(ev_dt, start_1w_date, today_date):
                continue
            p_title = str(p_item.get("title", "")).strip()
            if not p_title:
                continue
            p_cands = ([str(p_item.get("official_source_url", "")).strip()] if p_item.get("official_source_url") else []) + ["https://pib.gov.in/"]
            verified_pib = attach_official_source_fields({
                "date": ev_dt, "event_date": ev_dt,
                "region": "Haryana" if str(p_item.get("region", "")).strip().lower() == "haryana" else "India",
                "category": str(p_item.get("category", "General Studies")).strip(),
                "source_badge": "CA", "is_pib": True,
                "title": p_title, "title_hi": str(p_item.get("title_hi", "")).strip(),
                "details": str(p_item.get("details", "")).strip(), "details_hi": str(p_item.get("details_hi", "")).strip(),
                "lang_hi": str(p_item.get("title_hi", "")).strip(), "_is_new_or_updated": True,
            }, candidate_urls=p_cands, search_if_missing=True, max_links=3)
            if not is_placeholder_record(verified_pib):
                new_pib_final.append(cross_verify_item_across_sources(verified_pib, verification_index))

    merged_pib_items = merge_same_topic_tiles(retained_pib_items, new_pib_final, today_str, call_gemini_json, max_links=3, is_long_form=False)
    final_pib_items = sort_latest_first(self_dedupe_existing_tiles([cross_verify_item_across_sources(t, verification_index) for t in merged_pib_items], today_str, call_gemini_json, max_links=3, is_long_form=False), today_date)

    final_ca_items = enrich_no_cap_rosters_with_search(final_ca_items, client, models_to_try, force_recheck=False, max_search_calls=5)
    final_long_form_items = enrich_no_cap_rosters_with_search(final_long_form_items, client, models_to_try, force_recheck=False, max_search_calls=3)

    final_ca_items = strip_internal_flags(sanitize_pib_records([ensure_event_date_key_point(t, today_str) for t in final_ca_items]))
    final_long_form_items = strip_internal_flags(sanitize_pib_records([ensure_event_date_key_point(t, today_str) for t in final_long_form_items]))
    final_pib_items = strip_internal_flags(sanitize_pib_records([ensure_event_date_key_point(t, today_str) for t in final_pib_items]))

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
        json.dump({"last_successful_run_ist": now_iso_ist, "last_updated_ist": now_display_ist, "window": short_notes_window_label, "total_count": len(final_pib_items), "items": final_pib_items}, f, ensure_ascii=False, indent=2)

    print(f"Saved {len(clean_short_notes)} Q&A, {len(final_ca_items)} CA, {len(final_long_form_items)} Long Form, {len(final_pib_items)} PIB.")


if __name__ == "__main__":
    main()
