import json
import os
import re
import time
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

# Official & major newspaper/news RSS feeds for richer daily Current Affairs coverage
DIRECT_NEWS_RSS_FEEDS = [
    ("PIB India", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3"),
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
    "dbtindia.gov.in",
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
    "main.sci.gov.in",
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
)

BLOCKED_REDIRECT_HOSTS = (
    "news.google.com",
    "google.com",
    "facebook.com",
    "instagram.com",
    "youtube.com",
    "youtu.be",
    "x.com",
    "twitter.com",
    "t.me",
    "whatsapp.com",
    "bit.ly",
    "tinyurl.com",
)

ERROR_PAGE_MARKERS = (
    "page not found",
    "404 not found",
    "site under maintenance",
    "under construction",
    "service unavailable",
    "access denied",
)

OTHER_POST_SECTION_MARKERS = (
    "related updates",
    "related posts",
    "related jobs",
    "latest jobs",
    "upcoming last date",
    "you may also like",
    "popular posts",
    "trending",
    "more jobs",
    "recent posts",
    "check all latest sarkari job",
    "sarkari jobcity is not a government website",
)

NOISE_ATTR_MARKERS = (
    "sidebar",
    "widget",
    "related",
    "footer",
    "header",
    "nav",
    "menu",
    "comments",
    "author-box",
    "breadcrumb",
)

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
        if not host or any(b in host for b in BLOCKED_REDIRECT_HOSTS):
            return False
        if "sarkarijobcity.com" in host:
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
    url: str,
    timeout: int = 6,
    retries: int = 1,
    allow_403_waf: bool = False,
) -> str:
    norm = normalize_url(url)
    if not is_official_url(norm):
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
                    probe_url,
                    headers=HEADERS,
                    timeout=timeout,
                    allow_redirects=True,
                    stream=True,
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


def _is_inside_noise_or_other_post(el) -> bool:
    curr = el
    for _ in range(7):
        if not curr or getattr(curr, "name", None) is None:
            break
        attrs_blob = " ".join([
            str(curr.get("id", "")),
            " ".join(
                curr.get("class", [])
                if isinstance(curr.get("class"), list)
                else [str(curr.get("class", ""))]
            ),
        ]).lower()
        if any(m in attrs_blob for m in NOISE_ATTR_MARKERS):
            return True

        if curr.name in ("div", "section", "aside", "ul", "ol"):
            heading = curr.find(["h2", "h3", "h4"])
            if heading:
                h_text = " ".join(heading.get_text(" ", strip=True).split()).lower()
                if any(m in h_text for m in OTHER_POST_SECTION_MARKERS):
                    return True
        curr = curr.parent
    return False


def get_specific_post_container(soup: BeautifulSoup):
    for selector in (
        "article",
        ".entry-content",
        ".post-content",
        ".article-content",
        ".single-post-content",
        "main",
    ):
        found = soup.select_one(selector)
        if found and len(found.get_text(" ", strip=True)) > 150:
            return found
    return soup


def fallback_official_portals(item: dict, max_links: int = 3) -> list[str]:
    text = " ".join([
        str(item.get("title", "")),
        str(item.get("question", "")),
        str(item.get("answer", "")),
        str(item.get("text", "")),
        str(item.get("category", "")),
        str(item.get("details", "")),
        str(item.get("region", "")),
    ]).lower()

    portals: list[str] = []

    def add(u: str):
        if u and u not in portals:
            portals.append(u)

    if "pib" in text or item.get("is_pib"):
        add("https://pib.gov.in/")
    if "agristack" in text or "kisan pehchan" in text or "bharat vistaar" in text:
        add("https://agristack.gov.in/")
        add("https://agriwelfare.gov.in/")
    if any(k in text for k in ["khelo india", "youth affairs", "sports", "olympic", "wrestling", "commonwealth", "world cup", "grand slam", "cricket", "hockey", "shooting", "boxing"]):
        add("https://yas.gov.in/")
        add("https://kheloindia.gov.in/")
    if any(k in text for k in ["biopharma", "biotechnology", "recombinant", "bric", "dbt", "semicon", "semiconductor", "ai ", "artificial intelligence", "quantum", "supercomputer"]):
        add("https://dbtindia.gov.in/")
        add("https://www.meity.gov.in/")
        add("https://dst.gov.in/")
    if any(k in text for k in ["isro", "gaganyaan", "satellite", "space", "chandrayaan", "navic", "pslv", "lvm"]):
        add("https://www.isro.gov.in/")
    if any(k in text for k in ["drdo", "missile", "defence", "coast guard", "army", "navy", "air force", "hal", "ins ", "brahmos", "exercise"]):
        add("https://mod.gov.in/")
        add("https://www.drdo.gov.in/")
    if any(k in text for k in ["ramsar", "tiger reserve", "wildlife", "forest", "biodiversity", "wetland", "aravalli", "climate", "environment", "iucn"]):
        add("https://moef.gov.in/")
    if any(k in text for k in ["high court", "supreme court", "court", "judiciary", "tribunal", "lok adalat", "chief justice"]):
        if "delhi high court" in text:
            add("https://delhihighcourt.nic.in/")
        if "ngt" in text or "green tribunal" in text:
            add("https://greentribunal.gov.in/")
        if "supreme court" in text:
            add("https://main.sci.gov.in/")
        if "haryana" in text or "punjab" in text or "chandigarh" in text:
            add("https://highcourtchd.gov.in/")
        if not portals:
            add("https://main.sci.gov.in/")
    if any(k in text for k in ["vidhan sabha", "legislative assembly", "ratifies", "ratify", "chief secretary", "anurag rastogi"]):
        if "haryana" in text or "chief secretary" in text or "anurag rastogi" in text:
            add("https://csharyana.gov.in/")
            add("https://haryanaassembly.gov.in/")
        add("https://legislative.gov.in/")
    if any(k in text for k in ["hssc", "hpsc", "hbse", "haryana", "nayab", "kurukshetra", "hisar", "gurugram", "hansi", "jind", "panchkula", "faridabad", "rohtak", "sonipat", "karnal", "ambala", "sirsa"]):
        add("https://haryana.gov.in/")
        add("https://prharyana.gov.in/")
    if any(k in text for k in ["agriculture", "farmer", "crop", "msp", "kisan", "irrigation", "sugarcane", "horticulture", "dairy", "fisheries", "pmmsy"]):
        add("https://agriwelfare.gov.in/")
        add("https://icar.org.in/")
    if any(k in text for k in ["health", "hospital", "medical", "ayushman", "medicine", "aiims", "hiv", "aids", "icmr", "vaccine", "tb "]):
        add("https://mohfw.gov.in/")
        add("https://www.icmr.gov.in/")
    if any(k in text for k in ["education", "school", "university", "student", "scholarship", "nta", "cuet", "nep", "ncert"]):
        add("https://www.education.gov.in/")
    if any(k in text for k in ["rural", "panchayat", "mgnrega", "awas", "livelihood", "shg", "vb-g ram g"]):
        add("https://rural.nic.in/")
    if any(k in text for k in ["labour", "epfo", "worker", "employment", "skill"]):
        add("https://labour.gov.in/")
    if any(k in text for k in ["msme", "startup", "industry", "manufacturing", "export", "trade", "cepa", "fta", "gi tag", "navratna"]):
        add("https://commerce.gov.in/")
    if any(k in text for k in ["budget", "tax", "income tax", "finance commission", "gst", "fiscal"]):
        add("https://www.indiabudget.gov.in/")
        add("https://mof.gov.in/")
    if any(k in text for k in ["rbi", "repo", "monetary policy", "banking", "inflation", "nbfc", "sebi"]):
        add("https://www.rbi.org.in/")
    if any(k in text for k in ["census", "uidai", "aadhaar", "home affairs"]):
        add("https://www.mha.gov.in/")
        add("https://censusindia.gov.in/")
    if any(k in text for k in ["niti aayog", "index", "ranking"]):
        add("https://www.niti.gov.in/")
    if any(k in text for k in ["padma", "award", "sahitya", "jnanpith", "saraswati samman"]):
        add("https://www.padmaawards.gov.in/")
    if any(k in text for k in ["scheme", "yojana", "myscheme", "subsidy", "pension", "welfare"]):
        add("https://www.myscheme.gov.in/")
    if any(k in text for k in ["act", "amendment", "bill", "constitution", "parliament", "lok sabha", "rajya sabha"]):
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


def append_official_websites_to_details(
    details_text: str,
    urls: list[str],
    heading_label: str,
    max_links: int = 3,
) -> str:
    base = (details_text or "").strip()
    if not urls:
        return base
    clean_urls = [u for u in (normalize_url(x) for x in urls[:max_links]) if u]
    if not clean_urls:
        return base
    line = f"• {heading_label}: {', '.join(clean_urls)}"
    return f"{base}\n{line}" if base else line


def resolve_official_urls_for_item(
    item: dict,
    candidate_urls: list[str] | None = None,
    search_if_missing: bool = False,
    max_links: int = 3,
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
        title_str = str(item.get("title") or item.get("question") or item.get("text") or "").strip()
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
            working_fb = resolve_working_official_url(fb, allow_403_waf=True) or fb
            seen_domains.add(dom)
            chosen_urls.append(working_fb)

    return chosen_urls[:max_links], direct_verified


def attach_official_source_fields(
    item: dict,
    candidate_urls: list[str] | None = None,
    search_if_missing: bool = False,
    max_links: int = 3,
) -> dict:
    updated = dict(item)
    chosen_urls, direct_verified = resolve_official_urls_for_item(
        updated,
        candidate_urls=candidate_urls,
        search_if_missing=search_if_missing,
        max_links=max_links,
    )

    primary_url = chosen_urls[0] if chosen_urls else "https://www.india.gov.in/"
    primary_domain = get_domain_label(primary_url)
    domains_list = [get_domain_label(u) for u in chosen_urls]

    link_objects = [
        {"domain": get_domain_label(u), "label": format_display_site(u), "url": u}
        for u in chosen_urls
    ]

    title_low = str(updated.get("title", "")).lower()
    cat_low = str(updated.get("category", "")).lower()
    is_scheme_or_govt = bool(
        updated.get("is_pib")
        or updated.get("region") == "Haryana"
        or any(k in f"{title_low} {cat_low}" for k in [
            "scheme", "yojana", "pib", "govt", "government", "ministry", "policy",
            "cabinet", "act", "bill", "court", "rbi", "budget"
        ])
    )

    updated["official_source_url"] = primary_url
    updated["official_source_domain"] = primary_domain
    updated["official_source_urls"] = chosen_urls
    updated["official_source_domains"] = domains_list
    updated["official_source_links"] = link_objects
    updated["official_source_verified"] = True
    updated["official_source_mode"] = "verified_direct" if direct_verified else "verified_portal_set"
    updated["requires_official_source"] = is_scheme_or_govt
    updated["official_source_label"] = f"Official Website: {', '.join(chosen_urls)}"
    updated["official_source_label_hi"] = f"आधिकारिक वेबसाइट: {', '.join(chosen_urls)}"
    updated["details"] = append_official_websites_to_details(
        updated.get("details", ""),
        chosen_urls,
        "Official Website",
        max_links=max_links,
    )
    updated["details_hi"] = append_official_websites_to_details(
        updated.get("details_hi", ""),
        chosen_urls,
        "आधिकारिक वेबसाइट",
        max_links=max_links,
    )
    return updated


def get_direct_newspaper_rss(
    max_per_feed: int = 35,
    since_dt: datetime | None = None,
    now_ist: datetime | None = None,
) -> tuple[str, dict[str, list[str]], int]:
    """Fetches headlines from official news & major newspaper RSS feeds."""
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
    queries: list[str],
    window_days: int = 8,
    max_per_query: int = 95,
    since_dt: datetime | None = None,
    now_ist: datetime | None = None,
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

    text_out = "\n".join(items) if items else ""
    return text_out, discovered_official_urls, len(items)


def match_candidate_official_urls(title: str, discovered_map: dict[str, list[str]]) -> list[str]:
    t_low = (title or "").lower()
    t_tokens = {w for w in re.findall(r"[a-z0-9]{4,}", t_low)}
    if not t_tokens:
        return []
    matched = []
    for k, urls in discovered_map.items():
        k_tokens = {w for w in re.findall(r"[a-z0-9]{4,}", k)}
        if len(t_tokens & k_tokens) >= 2:
            for u in urls:
                if u not in matched:
                    matched.append(u)
    return matched[:6]


def search_google_for_exam_date(title: str) -> str:
    clean_title = re.sub(r"\s+", " ", (title or "")).strip()
    if not clean_title:
        return ""
    queries = [
        f'"{clean_title[:75]}" exam date',
        f"{clean_title[:65]} exam date admit card",
    ]
    snippets = []
    seen = set()
    for q in queries:
        try:
            encoded_q = urllib.parse.quote(q)
            url = f"https://news.google.com/rss/search?q={encoded_q}&hl=en-IN&gl=IN&ceid=IN:en"
            feed = feedparser.parse(url)
            for entry in feed.entries[:4]:
                pub = (entry.get("published") or "").strip()
                t = (entry.get("title") or "").strip()
                desc = BeautifulSoup(entry.get("summary") or "", "html.parser").get_text(" ", strip=True)[:220]
                line = f"[{pub}] {t} - {desc}"
                if line not in seen:
                    seen.add(line)
                    snippets.append(line)
        except Exception:
            continue
        if len(snippets) >= 4:
            break
    return " | ".join(snippets[:4])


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


def sort_by_date_desc(records: list[dict], fallback_date) -> list[dict]:
    return sorted(
        records,
        key=lambda r: parse_dd_mmm_yyyy(r.get("date", "")) or fallback_date,
        reverse=True,
    )


def normalize_additional_facts(raw_facts, max_facts: int = 3) -> list[str]:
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
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        text = re.sub(r"^[•➤\-\*]+\s*", "", text).strip()
        key = re.sub(r"\W+", "", text.lower())
        if text and key not in seen:
            seen.add(key)
            cleaned.append(text)
        if len(cleaned) >= max_facts:
            break
    return cleaned


def append_additional_facts_to_details(
    details_text: str,
    facts_list: list[str],
    heading_label: str,
    max_facts: int = 3,
) -> str:
    base = (details_text or "").strip()
    trimmed = (facts_list or [])[:max_facts]
    if not trimmed:
        return base
    lines = [f"• {heading_label}:"] + [f"➤ {fact}" for fact in trimmed]
    block = "\n".join(lines)
    return f"{base}\n{block}" if base else block


def enrich_tiles_with_additional_facts(tiles: list[dict], call_gemini_fn) -> list[dict]:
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
                "details": t.get("details", ""),
                "details_hi": t.get("details_hi", ""),
            }
            for i, t in enumerate(chunk)
        ]

        enrich_prompt = f"""
Analyze ONLY the generated Current Affairs tile texts below (title, title_hi, details, details_hi).
For each tile, provide UP TO 3 detailed, exam-useful static GS reference facts/points in English ("additional_facts") and Hindi ("additional_facts_hi") related to the topic, institutions, laws, constitutional provisions, geography, history, or schemes mentioned in that tile (without repeating identical wording already inside that tile's details, and with no upper word limit per point).

Rules:
- Return 1 to 3 facts/points per tile when relevant to the tile.
- Do NOT include the label "Additional Facts" or "अतिरिक्त तथ्य" or leading bullets/arrows inside the array strings (the script adds them automatically).
- Output ONLY a valid JSON array:
[
  {{
    "idx": 0,
    "additional_facts": [],
    "additional_facts_hi": []
  }}
]

TILES TO CHECK:
{json.dumps(payload, ensure_ascii=False)}
"""
        res = call_gemini_fn(enrich_prompt) or []
        for entry in res:
            if isinstance(entry, dict) and "idx" in entry:
                facts_by_idx[entry["idx"]] = {
                    "en": normalize_additional_facts(entry.get("additional_facts", []), max_facts=3),
                    "hi": normalize_additional_facts(entry.get("additional_facts_hi", []), max_facts=3),
                }

    updated_tiles = []
    for idx, tile in enumerate(tiles):
        tile_copy = dict(tile)
        found = facts_by_idx.get(idx, {"en": [], "hi": []})
        facts_en = found["en"][:3]
        facts_hi = found["hi"][:3]

        tile_copy["additional_facts"] = facts_en
        tile_copy["additional_facts_hi"] = facts_hi
        tile_copy["details"] = append_additional_facts_to_details(
            tile_copy.get("details", ""),
            facts_en,
            "Additional Facts",
            max_facts=3,
        )
        tile_copy["details_hi"] = append_additional_facts_to_details(
            tile_copy.get("details_hi", ""),
            facts_hi,
            "अतिरिक्त तथ्य",
            max_facts=3,
        )
        updated_tiles.append(tile_copy)

    return updated_tiles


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
                        "domain": host,
                        "label": format_display_site(host),
                        "url": norm,
                    })

    if not unique_links:
        for default_u in ("https://pib.gov.in/", "https://www.india.gov.in/"):
            host = get_domain_label(default_u)
            if host not in seen_hosts:
                seen_hosts.add(host)
                unique_urls.append(default_u)
                unique_links.append({
                    "domain": host,
                    "label": format_display_site(host),
                    "url": default_u,
                })

    inline_sites_str = ", ".join(item["label"] for item in unique_links)

    disclaimer_en = (
        "Disclaimer: This is an independent educational app for competitive exam preparation and is not a government app. "
        "Short Notes contain exam-oriented question-answer pairs compiled into their best-fitting categories. "
        f"Official websites for verification: {inline_sites_str}."
    )
    disclaimer_hi = (
        "अस्वीकरण: यह एक स्वतंत्र शैक्षिक ऐप है और यह सरकारी ऐप नहीं है। "
        "संक्षिप्त नोट्स प्रतियोगी परीक्षाओं की तैयारी के लिए तैयार किए गए प्रश्न-उत्तर हैं, जिनकी आधिकारिक पुष्टि संबंधित सरकारी पोर्टल पर करें। "
        f"आधिकारिक वेबसाइटें: {inline_sites_str}."
    )
    return unique_links, unique_urls, disclaimer_en, disclaimer_hi


def scrape_sarkari_job_city_candidates() -> list[dict]:
    base_url = "https://sarkarijobcity.com/"
    urls_to_check = [
        "https://sarkarijobcity.com/",
        "https://sarkarijobcity.com/latest-jobs/",
        "https://sarkarijobcity.com/admit-card/",
        "https://sarkarijobcity.com/result/",
        "https://sarkarijobcity.com/answer-key/",
        "https://sarkarijobcity.com/admission/",
    ]
    candidates = []
    seen_links = set()

    for page_url in urls_to_check:
        try:
            resp = requests.get(page_url, headers=HEADERS, timeout=12)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            for a in soup.find_all("a", href=True):
                if _is_inside_noise_or_other_post(a):
                    continue
                title = " ".join(a.get_text(" ", strip=True).split())
                href = urllib.parse.urljoin(base_url, a["href"].strip())
                if not href.startswith("https://sarkarijobcity.com/"):
                    continue
                if any(skip in href for skip in ["/category/", "/tag/", "/page/", "/author/", "#"]):
                    continue
                if len(title) < 10 or href in seen_links:
                    continue
                parent_text = " ".join(a.parent.get_text(" ", strip=True).split()) if a.parent else title
                seen_links.add(href)
                candidates.append({
                    "title": title,
                    "url": href,
                    "section_hint": page_url,
                    "context": parent_text[:450],
                })
        except Exception as e:
            print(f"Warning scraping {page_url}: {e}")

    return candidates[:35]


def enrich_sarkari_job_city_details(job_candidates: list[dict]) -> list[dict]:
    enriched = []
    date_keywords = (
        r"(?:start date|starting date|apply online|last date|closing date|end date|"
        r"exam date|examination date|admit card|result date|answer key|admission|post date|published|"
        r"आवेदन शुरू|अंतिम तिथि|परीक्षा तिथि|एडमिट कार्ड|रिजल्ट|आंसर की)"
    )

    for item in job_candidates[:25]:
        url = item["url"]
        page_snippet = item["context"]
        extracted_links = [url]
        clickable_urls: list[str] = []

        if url.startswith("http"):
            try:
                r = requests.get(url, headers=HEADERS, timeout=10)
                r.raise_for_status()
                s = BeautifulSoup(r.text, "html.parser")
                post_container = get_specific_post_container(s)
                post_text = " ".join(post_container.get_text(" ", strip=True).split())
                matches = re.findall(
                    rf".{{0,120}}{date_keywords}.{{0,120}}",
                    post_text,
                    flags=re.IGNORECASE,
                )

                for a in post_container.find_all("a", href=True):
                    if _is_inside_noise_or_other_post(a):
                        continue
                    raw_href = a["href"].strip()
                    if not raw_href or raw_href.startswith("#") or raw_href.lower().startswith(("javascript:", "mailto:", "tel:")):
                        continue
                    full_href = normalize_url(urllib.parse.urljoin(url, raw_href))
                    link_label = " ".join(a.get_text(" ", strip=True).split()).lower()
                    if full_href.startswith("http"):
                        if is_official_url(full_href) and full_href not in clickable_urls:
                            clickable_urls.append(full_href)
                        if any(
                            k in link_label or k in full_href.lower()
                            for k in ["admit", "result", "answer", "key", "apply", "admission", "notification", "official"]
                        ):
                            if full_href not in extracted_links:
                                extracted_links.append(full_href)

                page_snippet = " | ".join(matches[:8])[:1200] if matches else post_text[:800]
            except Exception:
                pass

        verified_clickable_links: list[str] = []
        for cand in clickable_urls:
            working = resolve_working_official_url(cand, allow_403_waf=True)
            if working and working not in verified_clickable_links:
                verified_clickable_links.append(working)
                if len(verified_clickable_links) >= 3:
                    break

        enriched.append({
            "title": item["title"],
            "url": url,
            "clickable_official_links": verified_clickable_links,
            "official_links": verified_clickable_links,
            "related_links": extracted_links[:8],
            "section_hint": item.get("section_hint", ""),
            "snippet": page_snippet,
        })
    return enriched


def build_short_notes_prompt(
    win_start: str,
    win_end: str,
    h_text: str,
    i_text: str,
    p_text: str,
    newspaper_text: str,
    detailed_reference_text: str = "",
    target_count: int = 70,
    incremental_note: str = "",
) -> str:
    return f"""
Role: Competitive Exam Current Affairs Question-Answer Compiler (HSSC, HCS, SSC, Railways, Defence & UPSC style).
Active Section Window: {win_start} to {win_end}.
{incremental_note}

REFERENCE STYLE (Match the crisp, exam-oriented Q&A style of Haryana Current Affairs PDFs & Kumar Gaurav Sir Marathon):
- Example EN Question: "Who was appointed as the Director General of Police (DGP) of Haryana in January 2026?"
- Example EN Answer: "Ajay Singhal (1992-batch IPS officer, replacing O.P. Singh)"
- Example HI Question: "जनवरी 2026 में हरियाणा का नया पुलिस महानिदेशक (DGP) किसे नियुक्त किया गया?"
- Example HI Answer: "अजय सिंघल (1992 बैच के IPS अधिकारी; ओ.पी. सिंह का स्थान लिया)"

RULES:
- Convert every high-yield exam fact from the raw headlines, major newspapers, AND the detailed/standard tiles below into crisp, self-contained **Short Question & Answer pairs** (`question`, `question_hi`, `answer`, `answer_hi`).
- Only include exam-relevant facts: appointments, schemes & amounts, rankings/indexes, awards, sports medals/venues, summits/themes, defence/space missions, AI/tech initiatives, GI tags, books/authors, important days, and Haryana state milestones.
- Aim for up to {target_count}+ distinct Q&A items across Haryana and National/International GS.
- No job/recruitment notices, no crime/accidents, no political speeches, and no URLs inside `question`/`answer`.

RAW HARYANA HEADLINES:
{h_text or "- None"}

RAW INDIA HEADLINES:
{i_text or "- None"}

RAW PIB HEADLINES:
{p_text or "- None"}

OFFICIAL & NEWSPAPER RSS HEADLINES (The Hindu, Indian Express, Tribune, TOI, LiveMint, ET, DD News, AIR News):
{newspaper_text or "- None"}

DETAILED / STANDARD TILES REFERENCE:
{detailed_reference_text or "- None"}

Output ONLY a valid JSON array:
[
  {{
    "date": "DD MMM YYYY",
    "region": "Haryana",
    "category": "Appointments",
    "question": "Clear, exam-oriented question in English without URLs?",
    "question_hi": "हिंदी में स्पष्ट व परीक्षा-उपयोगी प्रश्न बिना किसी लिंक के?",
    "answer": "Concise, exact factual answer in English (with key figure/date/context in parentheses if helpful).",
    "answer_hi": "हिंदी में सटीक व संक्षिप्त उत्तर (आवश्यक मुख्य आँकड़े/तिथि सहित)।",
    "official_source_url": ""
  }}
]
"""


def build_ca_prompt(
    win_start: str,
    win_end: str,
    h_text: str,
    i_text: str,
    target_items: int = 60,
    incremental_note: str = "",
) -> str:
    return f"""
Role: Exam-Oriented General Studies & Current Affairs Compiler (RWA GS Sudha, Drishti IAS, HSSC, HCS, SSC, UPSC style).
Active Section Window: {win_start} to {win_end}.
{incremental_note}

SELF-CONTAINED READER COMPLETENESS & FORMAT RULE:
- A reader studying ONLY Standard Notes must receive EVERY standard-eligible current event from the supplied headlines—EVEN IF its question-answer pair also appears in Short Notes or its deep dive appears in Long Form Notes.
- Include every distinct, verified current event from the supplied headlines (aim for {target_items}+ items on full runs; NO upper cap), balanced across Haryana and National/International GS topics.
- Do NOT merge multiple unrelated stories into one tile; keep each distinct event/update as its own tile.
- Write comprehensive, exam-ready bullet points with NO upper word limit per tile: use 4 "• " bullet points with clear topic labels:
  In English:
  • Key Event / Context: ...
  • Major Highlights & Figures: ...
  • Significance / Impact: ...
  • Exam Point: ...
  In Hindi:
  • मुख्य बिंदु / संदर्भ: ...
  • प्रमुख तथ्य व आँकड़े: ...
  • महत्व व प्रभाव: ...
  • परीक्षा बिंदु: ...
- Embed exact event dates, locations, figures, schemes, acts, articles, and static GS facts inside the points.

CRITICAL STRUCTURE RULES:
1. Each item MUST contain:
   - "date": Exact event date in "DD MMM YYYY" format within {win_start} to {win_end}
   - "region": "Haryana" (if related to Haryana or Chandigarh) OR "India" (for national/international news)
   - "category": Subject/Topic name
   - "title": Clean, concise topic heading in English WITHOUT dates inside the heading
   - "title_hi": हिंदी में संक्षिप्त व स्पष्ट शीर्षक बिना किसी तिथि/अवधि के
   - "details": Comprehensive point-wise exam notes in English formatted as 4 "• " bullet points with NO upper word limit.
   - "details_hi": हिंदी में विस्तृत व बिंदुवार परीक्षा नोट्स 4 "• " बुलेट बिंदुओं के रूप में बिना किसी अधिकतम शब्द सीमा के।
   - "official_source_url": Official government/institution URL if mentioned in headlines, else "".
2. NEVER put dates in "title" or "title_hi". No job/recruitment notices, no MCQs/Q&A, no political speeches, no crime/accidents. Sort newest first by date.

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
    "details": "• Key Event / Context: ...\\n• Major Highlights & Figures: ...\\n• Significance / Impact: ...\\n• Exam Point: ...",
    "details_hi": "• मुख्य बिंदु / संदर्भ: ...\\n• प्रमुख तथ्य व आँकड़े: ...\\n• महत्व व प्रभाव: ...\\n• परीक्षा बिंदु: ...",
    "official_source_url": ""
  }}
]
"""


def build_long_form_prompt(
    win_start: str,
    win_end: str,
    h_text: str,
    i_text: str,
    p_text: str,
    incremental_note: str = "",
) -> str:
    return f"""
Role: Comprehensive Long-Form Current Affairs & GS Compiler inspired by Union Budget 2026-27 (Pariksha Prahar), Tennis Grand Slam compilations, and Awards/Sports/Environment digests.
Active Section Window (Rolling 1 Month): {win_start} to {win_end}.
{incremental_note}

SELF-CONTAINED READER COMPLETENESS & DEPTH RULE:
- A reader studying ONLY Long Form Notes must receive EVERY major multi-fact event from the supplied headlines—EVEN IF its summary also appears in Short Notes or Standard Notes.
- Select all major multi-dimensional events from the supplied headlines (summits, budgets & economic packages, major schemes, sports championships & medal standings, space/defence missions, landmark rulings, major awards, environment/Ramsar/heritage, and major Haryana state initiatives).
- Each Long Form tile MUST contain AT LEAST TWICE (2x or more) the word count and information depth of a Standard Notes tile—detailed, thorough, structured exam notes with NO upper word limit.
- Separate details across distinct category/aspect bullets AND include explicit "Additional Points" and "Exam Perspective" points in BOTH English and Hindi:
  In English:
  • Background & Context: ...
  • Key Provisions, Figures & Breakdown by Aspect: ...
  • Institutional, Policy, Legal & Constitutional Linkages: ...
  • Regional, Economic & Sectoral Impact: ...
  • Additional Points (Static & Comparative Facts): ...
  • Exam Perspective (Why Important for Prelims, Mains, HCS, HSSC & SSC): ...
  In Hindi:
  • पृष्ठभूमि एवं संदर्भ: ...
  • प्रमुख प्रावधान, आँकड़े एवं श्रेणीवार विवरण: ...
  • संस्थागत, नीतिगत, कानूनी एवं संवैधानिक आयाम: ...
  • क्षेत्रीय, आर्थिक एवं क्षेत्रवार प्रभाव: ...
  • अतिरिक्त बिंदु (स्टैटिक एवं तुलनात्मक तथ्य): ...
  • परीक्षा दृष्टिकोण (प्रारंभिक, मुख्य, HCS, HSSC व SSC परीक्षाओं हेतु महत्व): ...

1. Each item MUST contain:
   - "date": Exact event date in "DD MMM YYYY" format within {win_start} to {win_end}
   - "region": "Haryana" OR "India"
   - "category": Subject/Topic name
   - "title": Clean, descriptive Long Form topic heading in English WITHOUT dates inside the heading
   - "title_hi": हिंदी में स्पष्ट व विस्तृत विषय शीर्षक बिना किसी तिथि के
   - "details": Comprehensive multi-category Long Form notes in English (6 "• " bullet points, >=2x depth/length of standard notes, NO upper word limit).
   - "details_hi": हिंदी में विस्तृत बहु-बिंदु लॉन्ग-फॉर्म नोट्स (6 "• " बुलेट बिंदु, मानक नोट्स से कम से कम दोगुनी जानकारी व अतिरिक्त बिंदु/परीक्षा दृष्टिकोण सहित, बिना किसी अधिकतम शब्द सीमा के)।
   - "official_source_urls": Array of up to 4 relevant official government/ministry/institution URLs (.gov.in / .nic.in / .org.in / .ac.in) covering the event.
2. NEVER put dates in "title" or "title_hi". No job/recruitment notices. Sort newest first by date.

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
    "category": "Economy & Policy",
    "title": "Clean Long Form Topic Heading Without Date",
    "title_hi": "बिना तिथि का स्पष्ट लॉन्ग-फॉर्म हिंदी शीर्षक",
    "details": "• Background & Context: ...\\n• Key Provisions, Figures & Breakdown by Aspect: ...\\n• Institutional, Policy, Legal & Constitutional Linkages: ...\\n• Regional, Economic & Sectoral Impact: ...\\n• Additional Points: ...\\n• Exam Perspective: ...",
    "details_hi": "• पृष्ठभूमि एवं संदर्भ: ...\\n• प्रमुख प्रावधान, आँकड़े एवं श्रेणीवार विवरण: ...\\n• संस्थागत, नीतिगत, कानूनी एवं संवैधानिक आयाम: ...\\n• क्षेत्रीय, आर्थिक एवं क्षेत्रवार प्रभाव: ...\\n• अतिरिक्त बिंदु: ...\\n• परीक्षा दृष्टिकोण: ...",
    "official_source_urls": ["https://pib.gov.in/", "https://www.india.gov.in/"]
  }}
]
"""


def build_pib_prompt(
    win_start: str,
    win_end: str,
    p_text: str,
    incremental_note: str = "",
) -> str:
    return f"""
Role: Official PIB (Press Information Bureau) Exam Notes Compiler for UPSC, SSC, Railways, and State PCS/HSSC.
Active Section Window: {win_start} to {win_end}.
{incremental_note}

Generate comprehensive PIB tiles in the exact same structure as Standard Current Affairs tiles, with "PIB" badge and NO upper word limit:
1. Each item MUST contain:
   - "date": Exact release/event date in "DD MMM YYYY" format within {win_start} to {win_end}
   - "region": "Haryana" (if related to Haryana or Chandigarh) OR "India" (for national/international PIB releases)
   - "source_badge": "PIB"
   - "is_pib": true
   - "category": Subject/Topic name
   - "title": Clean, concise topic heading in English WITHOUT dates inside the heading
   - "title_hi": हिंदी में संक्षिप्त व स्पष्ट शीर्षक बिना किसी तिथि/अवधि के
   - "details": Detailed point-wise exam notes in English formatted as 4 "• " bullet points with NO upper word limit.
   - "details_hi": हिंदी में विस्तृत व बिंदुवार परीक्षा नोट्स 4 "• " बुलेट बिंदुओं के रूप में बिना किसी अधिकतम शब्द सीमा के।
   - "official_source_url": Official pib.gov.in or relevant ministry .gov.in URL if present in headlines, else "https://pib.gov.in/".

PIB HEADLINES:
{p_text or "- None"}

Output ONLY a valid JSON array:
[
  {{
    "date": "DD MMM YYYY",
    "region": "India",
    "source_badge": "PIB",
    "is_pib": true,
    "category": "Governance & Rural Development",
    "title": "Clean PIB Topic Heading Without Date",
    "title_hi": "बिना तिथि का स्पष्ट PIB शीर्षक",
    "details": "• Key Event / Context: ...\\n• Major Highlights & Figures: ...\\n• Significance / Impact: ...\\n• Exam Point: ...",
    "details_hi": "• मुख्य बिंदु / संदर्भ: ...\\n• प्रमुख तथ्य व आँकड़े: ...\\n• महत्व व प्रभाव: ...\\n• परीक्षा बिंदु: ...",
    "official_source_url": "https://pib.gov.in/"
  }}
]
"""


def format_exam_date_display(start_dt, end_dt, raw_str: str) -> str:
    if start_dt and end_dt:
        if start_dt == end_dt:
            return start_dt.strftime("%d %b %Y")
        return f"{start_dt.strftime('%d %b %Y')} to {end_dt.strftime('%d %b %Y')}"
    if start_dt:
        return start_dt.strftime("%d %b %Y")
    if end_dt:
        return end_dt.strftime("%d %b %Y")
    return raw_str.strip() if raw_str else "Not specified"


def summarize_verification(records: list[dict]) -> dict[str, int]:
    verified = sum(1 for r in records if r.get("official_source_verified"))
    total = len(records)
    return {"verified": verified, "fallback_or_default": total - verified, "total": total}


def format_detailed_tiles_for_short_notes(tiles: list[dict], limit: int = 85) -> str:
    lines = []
    for t in tiles[:limit]:
        dt = str(t.get("date", "")).strip()
        reg = str(t.get("region", "")).strip()
        cat = str(t.get("category", "")).strip()
        title_en = str(t.get("title", "")).strip()
        title_hi = str(t.get("title_hi", "")).strip()
        det_en = re.sub(r"\s+", " ", str(t.get("details", "")).split("• Official Website:")[0]).strip()[:260]
        det_hi = re.sub(r"\s+", " ", str(t.get("details_hi", "")).split("• आधिकारिक वेबसाइट:")[0]).strip()[:260]
        lines.append(f"- [{dt} | {reg} | {cat}] EN: {title_en} — {det_en} | HI: {title_hi} — {det_hi}")
    return "\n".join(lines)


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

    if is_initial_bootstrap:
        print("Initial bootstrap run: seeding 1-week Short Q&A / Standard / PIB and 1-month Long Form timelines.")
        incremental_prompt_note = ""
    else:
        since_label = since_dt.strftime("%d %b %Y, %I:%M %p IST")
        print(
            f"Timestamp-anchored incremental run ({lookback_hours}h window): "
            f"fetching ONLY updates published between {since_label} and {now_ist.strftime('%d %b %Y, %I:%M %p IST')}."
        )
        incremental_prompt_note = (
            f"STRICT INCREMENTAL RULE: Only extract events from the supplied updates that occurred "
            f"between {since_label} and {now_ist.strftime('%d %b %Y, %I:%M %p IST')}. "
            f"Do NOT invent or backfill older events."
        )

    # Retain previous Short Q&A items still within 1 week
    retained_short_notes: list[dict] = []
    seen_short_keys: set[str] = set()
    for sn in prev_ca_data.get("short_notes", []):
        if isinstance(sn, dict) and is_within_window(sn.get("date", ""), start_1w_date, today_date):
            dedupe_src = sn.get("question") or sn.get("text", "")
            k = make_dedupe_key(dedupe_src)
            if k and k not in seen_short_keys and sn.get("question"):
                seen_short_keys.add(k)
                retained_short_notes.append(dict(sn))

    retained_standard_items: list[dict] = []
    seen_ca_keys: set[str] = set()
    for it in prev_ca_data.get("items", []):
        if isinstance(it, dict) and is_within_window(it.get("date", ""), start_1w_date, today_date):
            k = make_dedupe_key(it.get("title", ""))
            if k and k not in seen_ca_keys:
                seen_ca_keys.add(k)
                retained_standard_items.append(dict(it))

    retained_long_form_items: list[dict] = []
    seen_lf_keys: set[str] = set()
    for lf in prev_ca_data.get("long_form_items", []):
        if isinstance(lf, dict) and is_within_window(lf.get("date", ""), start_1m_date, today_date):
            k = make_dedupe_key(lf.get("title", ""))
            if k and k not in seen_lf_keys:
                seen_lf_keys.add(k)
                retained_long_form_items.append(dict(lf))

    retained_pib_items: list[dict] = []
    seen_pib_keys: set[str] = set()
    prev_pib_list = prev_pib_data.get("items", []) or prev_ca_data.get("pib_items", [])
    for pb in prev_pib_list:
        if isinstance(pb, dict) and is_within_window(pb.get("date", ""), start_1w_date, today_date):
            k = make_dedupe_key(pb.get("title", ""))
            if k and k not in seen_pib_keys:
                seen_pib_keys.add(k)
                retained_pib_items.append(dict(pb))

    haryana_queries = [
        "Haryana government scheme OR Haryana cabinet OR Nayab Singh Saini OR Haryana budget",
        "Haryana appointment OR Chief Secretary Haryana OR Anurag Rastogi OR HSSC OR Haryana High Court",
        "Haryana sports medal OR Haryana athlete OR Kurukshetra OR Gita Mahotsav OR Gurugram",
        "Haryana AI mission OR Haryana drone OR hydrogen train OR Haryana infrastructure IMT",
        "Haryana agriculture MSP OR Bhavantar Bharpai OR Aravalli Haryana OR wetland Haryana",
        "Haryana university OR scholarship OR hospital OR TB OR HIV OR police OR panchayat",
    ]

    india_queries = [
        "India Union Cabinet scheme OR government policy OR welfare scheme India",
        "Supreme Court judgment OR Parliament bill OR Constitutional amendment OR Election Commission India",
        "RBI monetary policy OR India GDP growth OR GST collection OR banking finance India",
        "ISRO space mission OR DRDO missile test OR Indian Navy Army Air Force exercise",
        "India science technology OR AI mission OR biotechnology OR health discovery India",
        "India environment OR Ramsar site OR tiger reserve OR UNESCO heritage site India",
        "India geography river dam project OR national park OR infrastructure expressway",
        "India art culture OR GI tag OR festival OR books authors awards honours",
        "India international summit OR bilateral MoU OR global index ranking OR important day theme",
    ]

    pib_queries = [
        "site:pib.gov.in Press Information Bureau India",
        "PIB release India ministry scheme cabinet mission",
        "PIB Press Information Bureau environment science economy agriculture culture",
    ]

    discovered_official_urls: dict[str, list[str]] = {}
    haryana_news, h_urls, h_count = get_combined_rss(
        haryana_queries, window_days=8, max_per_query=95, since_dt=since_dt, now_ist=now_ist
    )
    india_news, i_urls, i_count = get_combined_rss(
        india_queries, window_days=8, max_per_query=95, since_dt=since_dt, now_ist=now_ist
    )
    pib_news, p_urls, p_count = get_combined_rss(
        pib_queries, window_days=8, max_per_query=85, since_dt=since_dt, now_ist=now_ist
    )
    newspaper_news, np_urls, np_count = get_direct_newspaper_rss(
        max_per_feed=35, since_dt=since_dt, now_ist=now_ist
    )
    for d in (h_urls, i_urls, p_urls, np_urls):
        discovered_official_urls.update(d)

    total_new_headlines = h_count + i_count + p_count + np_count
    print(
        f"Fetched {total_new_headlines} new headlines "
        f"(Haryana={h_count}, India={i_count}, PIB={p_count}, Newspapers/Official={np_count})."
    )

    raw_sarkari_items = enrich_sarkari_job_city_details(scrape_sarkari_job_city_candidates())
    sarkari_clickable_by_url = {
        str(it.get("url", "")).strip(): it.get("clickable_official_links", [])
        for it in raw_sarkari_items
        if it.get("url")
    }

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

    client = genai.Client(api_key=api_key)

    models_to_try = [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-3.6-flash",
    ]

    def call_gemini_json(prompt_text: str):
        backoff_seconds = [3, 6]
        for model_name in models_to_try:
            for attempt in range(len(backoff_seconds) + 1):
                try:
                    print(f"Trying {model_name} (attempt {attempt + 1})...")
                    response = client.models.generate_content(
                        model=model_name,
                        contents=prompt_text,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            temperature=0.2,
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
                    print(f"{model_name} error: {err_str}")
                    if "404" in err_str or "NOT_FOUND" in err_str:
                        break
                    is_transient = (
                        ("503" in err_str)
                        or ("429" in err_str)
                        or ("500" in err_str)
                        or ("504" in err_str)
                        or ("UNAVAILABLE" in err_str)
                        or ("RESOURCE_EXHAUSTED" in err_str)
                    )
                    if is_transient and attempt < len(backoff_seconds):
                        wait_s = backoff_seconds[attempt]
                        print(f"Transient error, waiting {wait_s}s before retry...")
                        time.sleep(wait_s)
                    else:
                        break
        return None

    # --- PART 2: STANDARD / DETAILED NOTES (1-WEEK WINDOW, UNCHANGED STYLE) ---
    new_standard_final: list[dict] = []
    if (h_count + i_count + np_count) > 0:
        combined_india_src = "\n".join(filter(None, [india_news, newspaper_news]))
        ca_items = call_gemini_json(
            build_ca_prompt(
                start_date_1w, end_date, haryana_news, combined_india_src,
                target_items=min_tiles,
                incremental_note=incremental_prompt_note,
            )
        ) or []

        new_standard_raw: list[dict] = []
        for item in ca_items:
            st_date = str(item.get("date", today_str)).strip()
            if not is_within_window(st_date, start_1w_date, today_date):
                continue
            title_en = str(item.get("title", "")).strip()
            dedupe_key = make_dedupe_key(title_en)
            if title_en and dedupe_key not in seen_ca_keys:
                seen_ca_keys.add(dedupe_key)
                region_val = "Haryana" if str(item.get("region", "")).strip().lower() == "haryana" else "India"
                title_hi = str(item.get("title_hi", item.get("lang_hi", ""))).strip()
                details_en = str(item.get("details", "")).strip()
                details_hi = str(item.get("details_hi", "")).strip()
                cat_val = str(item.get("category", "General Studies")).strip()

                new_standard_raw.append({
                    "date": st_date,
                    "region": region_val,
                    "category": cat_val,
                    "source_badge": "CA",
                    "is_pib": False,
                    "title": title_en,
                    "title_hi": title_hi,
                    "details": details_en,
                    "details_hi": details_hi,
                    "lang_hi": title_hi,
                    "_raw_official_url": str(item.get("official_source_url", "")).strip(),
                })

        new_standard_raw = enrich_tiles_with_additional_facts(new_standard_raw, call_gemini_json)
        for row in new_standard_raw:
            raw_url = row.pop("_raw_official_url", "")
            cands = [raw_url] if raw_url else []
            cands.extend(match_candidate_official_urls(row["title"], discovered_official_urls))
            is_scheme_item = any(
                w in f"{row['title']} {row['category']} {row['details']}".lower()
                for w in ["scheme", "yojana", "pib", "mission"]
            )
            new_standard_final.append(
                attach_official_source_fields(
                    row,
                    candidate_urls=cands,
                    search_if_missing=is_scheme_item,
                    max_links=3,
                )
            )

    final_ca_items = sort_by_date_desc(retained_standard_items + new_standard_final, today_date)

    # --- PART 1: SHORT NOTES AS SHORT QUESTION-ANSWER PAIRS (1-WEEK WINDOW, NO PER-TILE URLS) ---
    new_short_notes: list[dict] = []
    if total_new_headlines > 0 or len(new_standard_final) > 0:
        tiles_for_short_ref = format_detailed_tiles_for_short_notes(
            new_standard_final if new_standard_final else final_ca_items,
            limit=85,
        )
        raw_short_notes = call_gemini_json(
            build_short_notes_prompt(
                start_date_1w, end_date, haryana_news, india_news, pib_news, newspaper_news,
                detailed_reference_text=tiles_for_short_ref,
                target_count=min_short_notes,
                incremental_note=incremental_prompt_note,
            )
        ) or []

        if is_initial_bootstrap and (len(retained_short_notes) + len(raw_short_notes) < min_short_notes):
            extra_short = call_gemini_json(
                build_short_notes_prompt(
                    start_date_1w, end_date, india_news, haryana_news, pib_news, newspaper_news,
                    detailed_reference_text=tiles_for_short_ref,
                    target_count=min_short_notes,
                    incremental_note=incremental_prompt_note,
                )
            ) or []
            raw_short_notes.extend(extra_short)

        for sn in raw_short_notes:
            sn_date = str(sn.get("date", today_str)).strip()
            if not is_within_window(sn_date, start_1w_date, today_date):
                continue
            sn_q = re.sub(r"\s+", " ", str(sn.get("question", "")).strip())
            sn_a = re.sub(r"\s+", " ", str(sn.get("answer", "")).strip())
            sn_key = make_dedupe_key(sn_q)
            if sn_q and sn_a and sn_key not in seen_short_keys:
                seen_short_keys.add(sn_key)
                sn_region = "Haryana" if str(sn.get("region", "")).strip().lower() == "haryana" else "India"
                sn_q_hi = re.sub(r"\s+", " ", str(sn.get("question_hi", "")).strip())
                sn_a_hi = re.sub(r"\s+", " ", str(sn.get("answer_hi", "")).strip())
                raw_sn_url = str(sn.get("official_source_url", "")).strip()
                cands = [raw_sn_url] if raw_sn_url else []
                cands.extend(match_candidate_official_urls(f"{sn_q} {sn_a}", discovered_official_urls))
                resolved_sn_urls, _ = resolve_official_urls_for_item(
                    {"question": sn_q, "answer": sn_a, "region": sn_region, "category": sn.get("category", "")},
                    candidate_urls=cands,
                    search_if_missing=False,
                    max_links=2,
                )
                new_short_notes.append({
                    "date": sn_date,
                    "region": sn_region,
                    "category": str(sn.get("category", "Exam Q&A")).strip(),
                    "question": sn_q,
                    "question_hi": sn_q_hi,
                    "answer": sn_a,
                    "answer_hi": sn_a_hi,
                    "text": sn_q,
                    "text_hi": sn_q_hi,
                    "_internal_official_urls": resolved_sn_urls,
                })

    all_short_notes = sort_by_date_desc(retained_short_notes + new_short_notes, today_date)
    (
        short_notes_official_links,
        short_notes_official_urls,
        short_notes_disclaimer,
        short_notes_disclaimer_hi,
    ) = build_short_notes_disclaimer(all_short_notes)

    clean_short_notes: list[dict] = []
    for sn_item in all_short_notes:
        clean_short_notes.append({
            "date": sn_item.get("date", today_str),
            "region": sn_item.get("region", "India"),
            "category": sn_item.get("category", "Exam Q&A"),
            "question": sn_item.get("question", ""),
            "question_hi": sn_item.get("question_hi", ""),
            "answer": sn_item.get("answer", ""),
            "answer_hi": sn_item.get("answer_hi", ""),
            "text": sn_item.get("question", ""),
            "text_hi": sn_item.get("question_hi", ""),
        })

    # --- PART 3: LONG FORM NOTES (ROLLING 1-MONTH WINDOW, 2X+ DEPTH, UP TO 4 OFFICIAL SITES) ---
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
                incremental_note=incremental_prompt_note,
            )
        ) or []

        for lf in raw_long_form:
            lf_date = str(lf.get("date", today_str)).strip()
            if not is_within_window(lf_date, start_1m_date, today_date):
                continue
            lf_title = str(lf.get("title", "")).strip()
            lf_key = make_dedupe_key(lf_title)
            if lf_title and lf_key not in seen_lf_keys:
                seen_lf_keys.add(lf_key)
                lf_region = "Haryana" if str(lf.get("region", "")).strip().lower() == "haryana" else "India"
                lf_title_hi = str(lf.get("title_hi", "")).strip()
                lf_details = str(lf.get("details", "")).strip()
                lf_details_hi = str(lf.get("details_hi", "")).strip()
                lf_cat = str(lf.get("category", "In-Depth GS")).strip()

                raw_lf_urls = lf.get("official_source_urls") if isinstance(lf.get("official_source_urls"), list) else []
                cands = [str(u).strip() for u in raw_lf_urls if str(u).strip()]
                cands.extend(match_candidate_official_urls(lf_title, discovered_official_urls))

                lf_record = {
                    "date": lf_date,
                    "region": lf_region,
                    "category": lf_cat,
                    "source_badge": "LONG_FORM",
                    "is_long_form": True,
                    "title": lf_title,
                    "title_hi": lf_title_hi,
                    "details": lf_details,
                    "details_hi": lf_details_hi,
                    "lang_hi": lf_title_hi,
                }
                new_long_form_final.append(
                    attach_official_source_fields(
                        lf_record,
                        candidate_urls=cands,
                        search_if_missing=True,
                        max_links=4,
                    )
                )

    final_long_form_items = sort_by_date_desc(retained_long_form_items + new_long_form_final, today_date)

    # --- PIB TILES (1-WEEK WINDOW, TIMESTAMP-ANCHORED + PRESERVED) ---
    new_pib_final: list[dict] = []
    if p_count > 0:
        raw_pib_items = call_gemini_json(
            build_pib_prompt(start_date_1w, end_date, pib_news, incremental_note=incremental_prompt_note)
        ) or []
        new_pib_raw: list[dict] = []
        for p_item in raw_pib_items:
            p_date_str = str(p_item.get("date", today_str)).strip()
            if not is_within_window(p_date_str, start_1w_date, today_date):
                continue
            p_title = str(p_item.get("title", "")).strip()
            p_key = make_dedupe_key(p_title)
            if p_title and p_key not in seen_pib_keys:
                seen_pib_keys.add(p_key)
                p_region = "Haryana" if str(p_item.get("region", "")).strip().lower() == "haryana" else "India"
                p_title_hi = str(p_item.get("title_hi", p_item.get("lang_hi", ""))).strip()
                p_details = str(p_item.get("details", "")).strip()
                p_details_hi = str(p_item.get("details_hi", "")).strip()

                new_pib_raw.append({
                    "date": p_date_str,
                    "region": p_region,
                    "category": str(p_item.get("category", "General Studies")).strip(),
                    "source_badge": "PIB",
                    "is_pib": True,
                    "title": p_title,
                    "title_hi": p_title_hi,
                    "details": p_details,
                    "details_hi": p_details_hi,
                    "lang_hi": p_title_hi,
                    "_raw_official_url": str(p_item.get("official_source_url", "")).strip(),
                })

        new_pib_raw = enrich_tiles_with_additional_facts(new_pib_raw, call_gemini_json)
        for p_row in new_pib_raw:
            raw_url = p_row.pop("_raw_official_url", "")
            p_cands = [raw_url, "[https://pib.gov.in/](https://pib.gov.in/)"] if raw_url else ["[https://pib.gov.in/](https://pib.gov.in/)"]
            p_cands.extend(match_candidate_official_urls(p_row["title"], discovered_official_urls))
            new_pib_final.append(
                attach_official_source_fields(
                    p_row,
                    candidate_urls=p_cands,
                    search_if_missing=True,
                    max_links=3,
                )
            )

    final_pib_items = sort_by_date_desc(retained_pib_items + new_pib_final, today_date)

    short_notes_window_label = f"{start_date_1w} to {end_date}"
    standard_window_label = f"{start_date_1w} to {end_date}"
    long_form_window_label = f"{start_date_1m} to {end_date}"
    pib_window_label = f"{start_date_1w} to {end_date}"

    short_notes_description_en = (
        f"1-Week Exam Q&A Short Notes ({short_notes_window_label}): Tap 'A' beside the language toggle to show or hide answers."
    )
    short_notes_description_hi = (
        f"1-सप्ताह परीक्षा प्रश्न-उत्तर संक्षिप्त नोट्स ({short_notes_window_label}): उत्तर देखने या छिपाने के लिए भाषा टॉगल के पास 'A' बटन दबाएँ।"
    )

    now_iso_ist = now_ist.isoformat()
    now_display_ist = now_ist.strftime("%d %b %Y, %I:%M %p IST")

    ca_output = {
        "last_successful_run_ist": now_iso_ist,
        "last_updated_ist": now_display_ist,
        "incremental_lookback_hours": lookback_hours if not is_initial_bootstrap else 168,
        "window": standard_window_label,
        "short_notes_window": short_notes_window_label,
        "long_form_window": long_form_window_label,
        "pib_window": pib_window_label,
        "short_notes_mode": "qa",
        "short_notes_description": short_notes_description_en,
        "short_notes_description_hi": short_notes_description_hi,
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
            "window": pib_window_label,
            "total_count": len(final_pib_items),
            "items": final_pib_items,
        }, f, ensure_ascii=False, indent=2)

    # --- PART 4: JOBS SECTION (ONLY ITEMS WITH A VERIFIED CLICKABLE OFFICIAL WEBSITE) ---
    jobs_prompt = f"""
Today's Date (IST): {today_str}

Extract structured entries from the sarkarijobcity.com candidate data below.
Each candidate has already been scoped to its own specific post area (excluding related/latest posts and sidebars), and "clickable_official_links" contains ONLY verified clickable <a href> official links from that specific post's area.

Classify each entry into one of:
- "job": Government job / recruitment notice
- "admission": Admission exam (such as MBBS, NEET, JRF, CSIR NET, CUET, JEE, B.Ed, university/college entrance, etc.)
- "admit_card": Admit card announcement
- "result": Exam result announcement
- "answer_key": Exam answer key announcement

For each entry, return:
- "entry_type": "job" | "admission" | "admit_card" | "result" | "answer_key"
- "title": Exact exam / job / admission heading matching that post
- "start_date": Application start date strictly in "DD MMM YYYY" format (or "Not specified")
- "last_date": Application last date strictly in "DD MMM YYYY" format (or "Not specified")
- "exam_start_date": Single exam date or first day of exam strictly in "DD MMM YYYY" format found in the candidate data (or "Not specified")
- "exam_end_date": Last day of exam strictly in "DD MMM YYYY" format found in the candidate data (same as exam_start_date if single day, or "Not specified")
- "announced_date": Date the admit card / notice was posted or announced strictly in "DD MMM YYYY" format (default to "{today_str}" if newly announced and exact date not stated)
- "release_date": Date result or answer key was declared/released strictly in "DD MMM YYYY" format (default to "{today_str}" if newly released today and exact date not stated)
- "official_source_url": Official clickable URL strictly from that item's own "clickable_official_links" (or "" if empty)
- "url": Exact URL from that item's own "url" field in candidate data
- "admit_card_url": Specific URL for admit card if available in that item's data (else empty string)
- "result_url": Specific URL for result if available in that item's data (else empty string)
- "answer_key_url": Specific URL for answer key if available in that item's data (else empty string)

Rules:
- Use ONLY exact URLs from that item's own "clickable_official_links" list.
- Output ONLY a valid JSON array.

CANDIDATE DATA:
{json.dumps(raw_sarkari_items, ensure_ascii=False)}
"""

    raw_extracted = call_gemini_json(jobs_prompt) or []

    missing_exam_indices = [
        idx for idx, entry in enumerate(raw_extracted)
        if not parse_dd_mmm_yyyy(entry.get("exam_start_date", "")) and str(entry.get("title", "")).strip()
    ]

    if missing_exam_indices:
        search_payload = [
            {
                "idx": idx,
                "title": str(raw_extracted[idx].get("title", "")).strip(),
                "google_search_results": search_google_for_exam_date(str(raw_extracted[idx].get("title", "")).strip()),
            }
            for idx in missing_exam_indices[:15]
        ]

        fallback_prompt = f"""
Today's Date (IST): {today_str}

For each item below, the exam date was not found on the job page. Inspect the google_search_results snippets and extract the exam date if clearly stated.
Return ONLY a valid JSON array:
[
  {{
    "idx": 0,
    "exam_start_date": "DD MMM YYYY or Not specified",
    "exam_end_date": "DD MMM YYYY or Not specified"
  }}
]

ITEMS:
{json.dumps(search_payload, ensure_ascii=False)}
"""
        fallback_dates = call_gemini_json(fallback_prompt) or []
        for fb in fallback_dates:
            if isinstance(fb, dict) and "idx" in fb:
                f_idx = fb["idx"]
                if 0 <= f_idx < len(raw_extracted):
                    ex_s = str(fb.get("exam_start_date", "")).strip()
                    ex_e = str(fb.get("exam_end_date", "")).strip()
                    if parse_dd_mmm_yyyy(ex_s):
                        raw_extracted[f_idx]["exam_start_date"] = ex_s
                    if parse_dd_mmm_yyyy(ex_e):
                        raw_extracted[f_idx]["exam_end_date"] = ex_e

    current_jobs = []
    upcoming_jobs = []
    admit_cards = []
    results = []
    answer_keys = []
    admissions = []
    skipped_missing_official = 0

    for entry in raw_extracted:
        etype = str(entry.get("entry_type", "job")).strip().lower()
        title = str(entry.get("title", "")).strip()
        item_url = str(entry.get("url", "")).strip()
        if not title or not item_url or item_url not in sarkari_clickable_by_url:
            continue

        verified_clickable = sarkari_clickable_by_url.get(item_url, [])
        if not verified_clickable:
            skipped_missing_official += 1
            continue

        final_off_url = ""
        llm_off_url = normalize_url(str(entry.get("official_source_url", "")).strip())
        if llm_off_url and llm_off_url in verified_clickable:
            final_off_url = llm_off_url
        else:
            final_off_url = verified_clickable[0]

        if not final_off_url:
            skipped_missing_official += 1
            continue

        off_domain = get_domain_label(final_off_url)

        s_dt = parse_dd_mmm_yyyy(entry.get("start_date", ""))
        l_dt = parse_dd_mmm_yyyy(entry.get("last_date", ""))
        ex_start_dt = parse_dd_mmm_yyyy(entry.get("exam_start_date", ""))
        ex_end_dt = parse_dd_mmm_yyyy(entry.get("exam_end_date", "")) or ex_start_dt
        ann_dt = parse_dd_mmm_yyyy(entry.get("announced_date", "")) or today_date
        rel_dt = parse_dd_mmm_yyyy(entry.get("release_date", "")) or today_date

        admit_url = str(entry.get("admit_card_url", "")).strip() or item_url
        res_url = str(entry.get("result_url", "")).strip() or item_url
        ans_url = str(entry.get("answer_key_url", "")).strip() or item_url

        exam_date_label = format_exam_date_display(
            ex_start_dt,
            ex_end_dt,
            str(entry.get("exam_start_date", "")),
        )

        if ex_end_dt:
            admit_card_active = today_date <= ex_end_dt
        else:
            admit_age_days = (today_date - ann_dt).days
            admit_card_active = (ann_dt <= today_date) and (0 <= admit_age_days <= 10)

        age_days = (today_date - rel_dt).days
        result_or_key_active = (rel_dt <= today_date) and (0 <= age_days <= 10)

        base_record = {
            "title": title,
            "entry_type": etype,
            "start_date": s_dt.strftime("%d %b %Y") if s_dt else "Not specified",
            "last_date": l_dt.strftime("%d %b %Y") if l_dt else "Not specified",
            "exam_date": exam_date_label,
            "exam_start_date": ex_start_dt.strftime("%d %b %Y") if ex_start_dt else "Not specified",
            "exam_end_date": ex_end_dt.strftime("%d %b %Y") if ex_end_dt else "Not specified",
            "announced_date": ann_dt.strftime("%d %b %Y"),
            "release_date": rel_dt.strftime("%d %b %Y"),
            "url": item_url,
            "reference_url": item_url,
            "reference_label": "Summary / sarkarijobcity.com",
            "reference_label_hi": "सारांश / sarkarijobcity.com",
            "official_source_url": final_off_url,
            "official_source_domain": off_domain,
            "official_source_label_clean": format_display_site(off_domain),
            "official_source_verified": True,
            "official_source_mode": "clickable_official_link",
            "requires_official_source": True,
            "official_source_label": f"Official Source: {off_domain}",
            "official_source_label_hi": f"आधिकारिक स्रोत: {off_domain}",
            "admit_card_url": admit_url if admit_card_active else "",
            "admit_card_active": admit_card_active,
            "result_url": res_url if result_or_key_active else "",
            "result_active": result_or_key_active,
            "answer_key_url": ans_url if result_or_key_active else "",
            "answer_key_active": result_or_key_active,
        }

        if etype == "admission":
            if l_dt and l_dt < today_date:
                continue
            admissions.append(base_record)
            continue

        if etype == "admit_card":
            if admit_card_active:
                admit_cards.append(base_record)
            continue

        if etype == "result":
            if result_or_key_active:
                results.append(base_record)
            continue

        if etype == "answer_key":
            if result_or_key_active:
                answer_keys.append(base_record)
            continue

        if l_dt and l_dt < today_date:
            continue

        job_record = dict(base_record)
        if s_dt and s_dt > today_date:
            job_record["status"] = "upcoming"
            upcoming_jobs.append(job_record)
        else:
            job_record["status"] = "current"
            current_jobs.append(job_record)

    all_active_and_upcoming = current_jobs + upcoming_jobs

    jobs_output = {
        "last_successful_run_ist": now_iso_ist,
        "last_updated_ist": now_display_ist,
        "source": "[https://sarkarijobcity.com/](https://sarkarijobcity.com/)",
        "total_count": len(all_active_and_upcoming),
        "current_count": len(current_jobs),
        "upcoming_count": len(upcoming_jobs),
        "admit_card_count": len(admit_cards),
        "result_count": len(results),
        "answer_key_count": len(answer_keys),
        "admission_count": len(admissions),
        "skipped_without_official_link": skipped_missing_official,
        "jobs": all_active_and_upcoming,
        "current_jobs": current_jobs,
        "upcoming_jobs": upcoming_jobs,
        "admit_cards": admit_cards,
        "results": results,
        "answer_keys": answer_keys,
        "admissions": admissions,
    }

    with open("jobs.json", "w", encoding="utf-8") as f:
        json.dump(jobs_output, f, ensure_ascii=False, indent=2)

    ca_stats = summarize_verification(final_ca_items)
    lf_stats = summarize_verification(final_long_form_items)
    pib_stats = summarize_verification(final_pib_items)
    job_stats = summarize_verification(all_active_and_upcoming)

    print(
        f"Saved {len(clean_short_notes)} short Q&A notes (+{len(new_short_notes)} new, disclaimer sites: {len(short_notes_official_links)}), "
        f"{len(final_ca_items)} standard CA tiles (+{len(new_standard_final)} new, verified links: {ca_stats['verified']}/{ca_stats['total']}), "
        f"{len(final_long_form_items)} long-form tiles (+{len(new_long_form_final)} new, {long_form_window_label}, verified links: {lf_stats['verified']}/{lf_stats['total']}), "
        f"{len(final_pib_items)} PIB tiles (+{len(new_pib_final)} new, {pib_window_label}, verified links: {pib_stats['verified']}/{pib_stats['total']}), "
        f"{len(current_jobs)} current jobs, {len(upcoming_jobs)} upcoming jobs (verified links: {job_stats['verified']}/{job_stats['total']}), "
        f"{len(admit_cards)} admit cards, {len(results)} results, {len(answer_keys)} answer keys, "
        f"{len(admissions)} admissions (skipped {skipped_missing_official} items without a clickable official link in the post area)."
    )


if __name__ == "__main__":
    main()
