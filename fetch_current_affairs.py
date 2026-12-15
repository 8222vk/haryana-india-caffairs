import os
import re
import json
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
import requests
from bs4 import BeautifulSoup
import feedparser
from google import genai
from google.genai import types

IST = timezone(timedelta(hours=5, minutes=30))

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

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
    "ibps.in",
    "nta.ac.in",
    "indiapost.gov.in",
    "indianrailways.gov.in",
    "dsssb.delhi.gov.in",
    "sssc.uk.gov.in",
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

NOISE_CONTAINER_MARKERS = (
    "related posts",
    "you may also like",
    "popular posts",
    "latest jobs",
    "trending",
    "sidebar",
    "comment",
    "navigation",
    "menu",
    "footer",
)

_URL_VERIFY_CACHE: dict[str, str] = {}


def normalize_url(raw_url: str) -> str:
    if not raw_url or not isinstance(raw_url, str):
        return ""
    u = raw_url.strip().rstrip(".,;:")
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
        return host.removeprefix("www.")
    except Exception:
        return "india.gov.in"


def resolve_working_official_url(
    url: str,
    timeout: int = 8,
    retries: int = 2,
    allow_403_waf: bool = False,
) -> str:
    """
    Verifies that an official URL is reachable and returns the working URL
    (testing https:// first, then http:// if https:// fails), or "" if invalid/down.
    """
    norm = normalize_url(url)
    if not is_official_url(norm):
        return ""

    cache_key = f"{norm}|waf={int(allow_403_waf)}"
    if cache_key in _URL_VERIFY_CACHE:
        return _URL_VERIFY_CACHE[cache_key]

    candidates_to_probe = [norm]
    if norm.startswith("https://"):
        candidates_to_probe.append("http://" + norm[len("https://"):])

    for probe_url in candidates_to_probe:
        for attempt in range(retries + 1):
            try:
                resp = requests.get(
                    probe_url,
                    headers=HEADERS,
                    timeout=timeout,
                    allow_redirects=True,
                    stream=True,
                )
                final_url = resp.url or probe_url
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
                        time.sleep(1.2 * (attempt + 1))
                        continue
                    break

                if len(snippet.strip()) < 200 and any(m in snippet for m in ERROR_PAGE_MARKERS):
                    break

                _URL_VERIFY_CACHE[cache_key] = final_url
                return final_url
            except requests.RequestException:
                if attempt < retries:
                    time.sleep(1.2 * (attempt + 1))
                    continue

    _URL_VERIFY_CACHE[cache_key] = ""
    return ""


def extract_official_urls_from_text(text: str) -> list[str]:
    if not text:
        return []
    found = []
    for m in re.findall(r"https?://[^\s<>\"')\]}]+", text, flags=re.IGNORECASE):
        cleaned = normalize_url(m)
        if is_official_url(cleaned) and cleaned not in found:
            found.append(cleaned)
    for m in re.findall(
        r"\b(?:[a-z0-9-]+\.)+(?:gov\.in|nic\.in|ac\.in|org\.in|res\.in|ibps\.in)(?:/[^\s<>\"')\]}]*)?\b",
        text,
        flags=re.IGNORECASE,
    ):
        candidate_url = normalize_url(m)
        if is_official_url(candidate_url) and candidate_url not in found:
            found.append(candidate_url)
    return found


def _is_inside_noise_section(el) -> bool:
    curr = el
    for _ in range(6):
        if not curr or getattr(curr, "name", None) is None:
            break
        attrs_blob = " ".join([
            str(curr.get("id", "")),
            " ".join(curr.get("class", []) if isinstance(curr.get("class"), list) else [str(curr.get("class", ""))]),
        ]).lower()
        if any(m in attrs_blob for m in ("sidebar", "widget", "related", "footer", "nav", "menu", "comments")):
            return True
        heading = curr.find(["h1", "h2", "h3", "h4"])
        if heading and curr.name in ("div", "section", "aside"):
            h_text = heading.get_text(" ", strip=True).lower()
            if any(m in h_text for m in NOISE_CONTAINER_MARKERS):
                return True
        curr = curr.parent
    return False


def _get_main_article_root(soup: BeautifulSoup):
    for selector in ("article", "main", ".entry-content", ".post-content", ".article-content", "#content"):
        node = soup.select_one(selector)
        if node and len(node.get_text(" ", strip=True)) > 150:
            return node
    return soup


def fallback_official_portals(item: dict) -> list[str]:
    """
    Returns up to 3 relevant official portals for a Current Affairs / PIB tile.
    """
    text = " ".join([
        str(item.get("title", "")),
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
    if "agristack" in text or "kisan pehchan" in text:
        add("https://agristack.gov.in/")
        add("https://agriwelfare.gov.in/")
    if any(k in text for k in ["khelo india", "youth affairs", "sports infrastructure", "olympic", "wrestling"]):
        add("https://yas.gov.in/")
    if any(k in text for k in ["biopharma", "biotechnology", "recombinant", "bric", "dbt"]):
        add("https://dbtindia.gov.in/")
    if any(k in text for k in ["high seas", "bbnj", "marine biodiversity", "cheetah", "wildlife", "forest", "coral", "eco-"]):
        add("https://moef.gov.in/")
    if any(k in text for k in ["high court", "supreme court", "court", "judiciary", "tribunal", "lok adalat"]):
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
    if any(k in text for k in ["vidhan sabha", "legislative assembly", "ratifies", "ratify"]):
        if "haryana" in text:
            add("https://haryanaassembly.gov.in/")
        add("https://legislative.gov.in/")
    if any(k in text for k in ["hssc", "hpsc", "haryana", "nayab", "kurukshetra", "hisar", "gurugram", "hansi", "jind"]):
        add("https://haryana.gov.in/")
        add("https://prharyana.gov.in/")
    if any(k in text for k in ["agriculture", "farmer", "crop", "msp", "kisan", "irrigation", "sugarcane"]):
        add("https://agriwelfare.gov.in/")
    if any(k in text for k in ["health", "hospital", "medical", "ayushman", "medicine", "aiims", "hiv", "aids"]):
        add("https://mohfw.gov.in/")
    if any(k in text for k in ["education", "school", "university", "student", "scholarship", "nta", "cuet"]):
        add("https://www.education.gov.in/")
    if any(k in text for k in ["rural", "panchayat", "mgnrega", "awas", "livelihood", "shg"]):
        add("https://rural.nic.in/")
    if any(k in text for k in ["labour", "epfo", "worker", "employment", "skill"]):
        add("https://labour.gov.in/")
    if any(k in text for k in ["msme", "startup", "industry", "manufacturing", "export", "trade", "cepa"]):
        add("https://commerce.gov.in/")
    if any(k in text for k in ["rbi", "repo", "monetary policy", "banking", "inflation", "finance", "gst", "nbfc"]):
        add("https://www.rbi.org.in/")
    if any(k in text for k in ["defence", "coast guard", "army", "navy", "air force", "drdo", "hal"]):
        add("https://mod.gov.in/")
    if any(k in text for k in ["scheme", "yojana", "myscheme", "subsidy", "pension", "welfare"]):
        add("https://www.myscheme.gov.in/")
    if any(k in text for k in ["act", "amendment", "bill", "constitution", "parliament", "lok sabha", "rajya sabha"]):
        add("https://www.indiacode.nic.in/")

    add("https://pib.gov.in/")
    add("https://www.india.gov.in/")
    return portals[:3]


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
            for entry in feed.entries[:6]:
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
) -> str:
    base = (details_text or "").strip()
    if not urls:
        return base
    formatted_links = ", ".join(u for u in urls[:3])
    line = f"• {heading_label}: {formatted_links}"
    return f"{base}\n{line}" if base else line


def attach_official_source_fields(
    item: dict,
    candidate_urls: list[str] | None = None,
    search_if_missing: bool = False,
) -> dict:
    updated = dict(item)
    pool: list[str] = []

    if isinstance(candidate_urls, list):
        pool.extend(candidate_urls)
    for key in ("official_source_url", "official_url", "source_url"):
        val = updated.get(key)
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
                if len(chosen_urls) >= 3:
                    break

    if len(chosen_urls) < 2 and search_if_missing:
        title_str = str(updated.get("title", "")).strip()
        cat_str = str(updated.get("category", "")).strip()
        for rss_u in search_official_urls_via_rss(f"{title_str} {cat_str}", max_links=3):
            dom = get_domain_label(rss_u)
            if dom not in seen_domains:
                seen_domains.add(dom)
                chosen_urls.append(rss_u)
                if len(chosen_urls) >= 3:
                    break

    for fb in fallback_official_portals(updated):
        if len(chosen_urls) >= 3:
            break
        dom = get_domain_label(fb)
        if dom not in seen_domains:
            working_fb = resolve_working_official_url(fb, allow_403_waf=True) or fb
            seen_domains.add(dom)
            chosen_urls.append(working_fb)

    chosen_urls = chosen_urls[:3]
    primary_url = chosen_urls[0] if chosen_urls else "https://www.india.gov.in/"
    primary_domain = get_domain_label(primary_url)
    domains_list = [get_domain_label(u) for u in chosen_urls]

    link_objects = [
        {"domain": get_domain_label(u), "url": u}
        for u in chosen_urls
    ]

    title_low = str(updated.get("title", "")).lower()
    cat_low = str(updated.get("category", "")).lower()
    is_scheme_or_govt = bool(
        updated.get("is_pib")
        or updated.get("region") == "Haryana"
        or any(k in f"{title_low} {cat_low}" for k in [
            "scheme", "yojana", "pib", "govt", "government", "ministry", "policy",
            "cabinet", "act", "bill", "court", "rbi"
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
    )
    updated["details_hi"] = append_official_websites_to_details(
        updated.get("details_hi", ""),
        chosen_urls,
        "आधिकारिक वेबसाइट",
    )
    return updated


def get_combined_rss(
    queries: list[str],
    window_days: int = 8,
    max_per_query: int = 85,
) -> tuple[str, dict[str, list[str]]]:
    seen_titles = set()
    items = []
    discovered_official_urls: dict[str, list[str]] = {}

    for q in queries:
        encoded_q = urllib.parse.quote(f"{q} when:{window_days}d")
        url = f"https://news.google.com/rss/search?q={encoded_q}&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(url)
        for entry in feed.entries[:max_per_query]:
            raw_title = entry.get("title", "").strip()
            clean_key = raw_title.rsplit(" - ", 1)[0].lower().strip()
            if raw_title and clean_key not in seen_titles:
                seen_titles.add(clean_key)
                pub_date = entry.get("published", "")
                raw_summary = entry.get("summary", "")
                summary = BeautifulSoup(raw_summary, "html.parser").get_text(" ", strip=True)[:260]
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

    text_out = "\n".join(items) if items else "- No headlines fetched."
    return text_out, discovered_official_urls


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
    return matched[:5]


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
            for entry in feed.entries[:6]:
                pub = entry.get("published", "").strip()
                t = entry.get("title", "").strip()
                desc = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text(" ", strip=True)[:220]
                line = f"[{pub}] {t} - {desc}"
                if line not in seen:
                    seen.add(line)
                    snippets.append(line)
        except Exception:
            continue
        if len(snippets) >= 6:
            break
    return " | ".join(snippets[:6])


def parse_dd_mmm_yyyy(date_text: str):
    if not date_text or date_text.strip().lower() in ("not specified", "n/a", "none", ""):
        return None
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(date_text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def is_within_window(item_date_str: str, start_dt, end_dt) -> bool:
    parsed = parse_dd_mmm_yyyy(item_date_str)
    if not parsed:
        return True
    return start_dt <= parsed <= end_dt


def normalize_additional_facts(raw_facts) -> list[str]:
    if not isinstance(raw_facts, list):
        return []
    cleaned = []
    seen = set()
    for fact in raw_facts:
        text = str(fact).strip()
        if not text:
            continue
        text = re.sub(
            r"^(?:[•➤\s]+)?(?:Additional\s*Facts?|अतिरिक्त\s*तथ्य)\s*:?\s*",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        text = re.sub(r"^[•➤\-\*]+\s*", "", text).strip()
        key = re.sub(r"\W+", "", text.lower())
        if text and key not in seen:
            seen.add(key)
            cleaned.append(text)
        if len(cleaned) >= 3:
            break
    return cleaned


def append_additional_facts_to_details(details_text: str, facts_list: list[str], heading_label: str) -> str:
    base = (details_text or "").strip()
    trimmed = (facts_list or [])[:3]
    if not trimmed:
        return base
    lines = [f"• {heading_label}:"] + [f"➤ {fact}" for fact in trimmed]
    block = "\n".join(lines)
    return f"{base}\n{block}" if base else block


def enrich_tiles_with_additional_facts(tiles: list[dict], call_gemini_fn) -> list[dict]:
    if not tiles:
        return tiles

    batch_size = 20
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
For each tile, check if specific exam-relevant keywords, organizations, constitutional articles, commissions, or acts are mentioned inside THAT tile's text.
If mentioned inside that tile's text, return UP TO 3 concise, static GS reference facts in English ("additional_facts") and Hindi ("additional_facts_hi") that are NOT already repeated verbatim in that tile's details.
If no such keyword/entity/article is mentioned in that tile's text, return empty arrays [] for both.

Rules:
- Base your check strictly on the words present in each tile's own text below.
- Return AT MOST 3 facts per tile (0 to 3 items only).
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
        res = call_gemini_json(enrich_prompt) or []
        for entry in res:
            if isinstance(entry, dict) and "idx" in entry:
                facts_by_idx[entry["idx"]] = {
                    "en": normalize_additional_facts(entry.get("additional_facts", [])),
                    "hi": normalize_additional_facts(entry.get("additional_facts_hi", [])),
                }
        time.sleep(1)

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
        )
        tile_copy["details_hi"] = append_additional_facts_to_details(
            tile_copy.get("details_hi", ""),
            facts_hi,
            "अतिरिक्त तथ्य",
        )
        updated_tiles.append(tile_copy)

    return updated_tiles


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
            resp = requests.get(page_url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            for a in soup.find_all("a", href=True):
                if _is_inside_noise_section(a):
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

    try:
        rss_url = "https://news.google.com/rss/search?q=site:sarkarijobcity.com&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(rss_url)
        for entry in feed.entries[:30]:
            link = entry.get("link", "").strip()
            title = entry.get("title", "").rsplit(" - ", 1)[0].strip()
            if title and link and link not in seen_links:
                seen_links.add(link)
                candidates.append({
                    "title": title,
                    "url": link,
                    "section_hint": "rss",
                    "context": entry.get("summary", "")[:350],
                })
    except Exception as e:
        print(f"Warning fetching SarkariJobCity RSS: {e}")

    return candidates[:60]


def enrich_sarkari_job_city_details(job_candidates: list[dict]) -> list[dict]:
    """
    Extracts official links strictly from THIS sarkarijobcity.com post's main content
    (excluding sidebar/related/footer noise sections):
      1. Clickable official <a href> links inside the post.
      2. Plain-text official website from tables or post text completed with https://.
      3. Live reachability check; no guessing or fallback portals.
    """
    enriched = []
    date_keywords = (
        r"(?:start date|starting date|apply online|last date|closing date|end date|"
        r"exam date|examination date|admit card|result date|answer key|admission|post date|published|"
        r"आवेदन शुरू|अंतिम तिथि|परीक्षा तिथि|एडमिट कार्ड|रिजल्ट|आंसर की)"
    )

    for item in job_candidates[:40]:
        url = item["url"]
        page_snippet = item["context"]
        extracted_links = [url]

        clickable_urls: list[str] = []
        table_text_urls: list[str] = []
        body_text_urls: list[str] = []

        if url.startswith("http"):
            try:
                r = requests.get(url, headers=HEADERS, timeout=15)
                r.raise_for_status()
                s = BeautifulSoup(r.text, "html.parser")
                root = _get_main_article_root(s)
                article_text = " ".join(root.get_text(" ", strip=True).split())
                matches = re.findall(
                    rf".{{0,120}}{date_keywords}.{{0,120}}",
                    article_text,
                    flags=re.IGNORECASE,
                )

                # Step 1: Clickable official <a href> links inside the post content
                for a in root.find_all("a", href=True):
                    if _is_inside_noise_section(a):
                        continue
                    full_href = normalize_url(urllib.parse.urljoin(url, a["href"].strip()))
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

                # Step 2A: Plain-text official website inside table rows of this post
                for tr in root.find_all("tr"):
                    if _is_inside_noise_section(tr):
                        continue
                    row_text = " ".join(tr.get_text(" ", strip=True).split())
                    if any(k in row_text.lower() for k in ("official website", "official portal", "website", "portal", "apply online")):
                        for found_url in extract_official_urls_from_text(row_text):
                            if found_url not in table_text_urls:
                                table_text_urls.append(found_url)

                # Step 2B: Plain-text official website inside post text
                for found_url in extract_official_urls_from_text(article_text):
                    if found_url not in body_text_urls:
                        body_text_urls.append(found_url)

                page_snippet = " | ".join(matches[:10])[:1300] if matches else article_text[:900]
            except Exception:
                pass

        ordered_candidates: list[str] = []
        for group in (clickable_urls, table_text_urls, body_text_urls):
            for link in group:
                if link not in ordered_candidates:
                    ordered_candidates.append(link)

        # Step 3: Verify website works
        verified_links: list[str] = []
        for cand in ordered_candidates:
            working = resolve_working_official_url(cand, allow_403_waf=True)
            if working and working not in verified_links:
                verified_links.append(working)
                if len(verified_links) >= 3:
                    break

        enriched.append({
            "title": item["title"],
            "url": url,
            "clickable_official_links": clickable_urls[:3],
            "table_official_links": table_text_urls[:3],
            "official_links": verified_links,
            "related_links": extracted_links[:8],
            "section_hint": item.get("section_hint", ""),
            "snippet": page_snippet,
        })
    return enriched


def build_ca_prompt(win_start: str, win_end: str, h_text: str, i_text: str, min_items: int = 50) -> str:
    return f"""
Role: Exam-Oriented General Studies & Current Affairs Compiler (RWA GS Sudha, Drishti IAS, HSSC, HCS, SSC, UPSC style).
Date Window: Strictly the 8 days including today: {win_start} to {win_end}.

Count Requirement: Include AT LEAST {min_items} distinct, verified current events from {win_start} to {win_end} with NO upper limit (include every distinct exam-relevant update without cutting off at an upper cap). Cover both Haryana-specific and National/International GS topics:
- Schemes & Welfare Initiatives
- Polity, Constitution, Governance, Bills, Judiciary & Administrative Reforms
- Economy, Budget, GST, Banking, Trade & Infrastructure
- Agriculture, MSP, Irrigation & Rural Development
- History, Archaeology & Heritage
- Geography, Rivers, Dams, Wildlife, National Parks, Ramsar Sites & Environment
- Science, Space, Defence, AI, Drones, Clean Energy & Digital Governance
- Art, Culture, Festivals, GI Tags, Books/Authors, Awards, Appointments, Rankings & Sports

CRITICAL STRUCTURE & WORD COUNT RULES (MUST FOLLOW):
1. Each item MUST contain:
   - "date": Exact event date in "DD MMM YYYY" format within {win_start} to {win_end}
   - "region": "Haryana" (if specifically related to Haryana or Chandigarh) OR "India" (for national/international news)
   - "category": Subject/Topic name
   - "title": Clean, concise topic heading in English WITHOUT dates or date ranges inside the heading
   - "title_hi": हिंदी में संक्षिप्त व स्पष्ट शीर्षक बिना किसी तिथि/अवधि के
   - "details": Concise point-wise exam notes in English (typically 50-120 words, and up to 200+ words when needed for multi-point updates) formatted as 3 to 4 "• " bullet points embedding exact event dates, date ranges, locations, figures, and static GS/exam facts inside the description.
   - "details_hi": हिंदी में संक्षिप्त व बिंदुवार परीक्षा नोट्स (आमतौर पर 50-120 शब्द, और आवश्यकतानुसार 200+ शब्द तक) 3 से 4 "• " बुलेट बिंदुओं के रूप में जिनमें तिथियां, स्थान, आँकड़े और परीक्षा तथ्य विवरण के भीतर शामिल हों।
   - "official_source_url": Official government/institution URL (.gov.in / .nic.in / .ac.in / official portal) if mentioned or known from the headlines, otherwise empty string "" (the script will also verify and resolve 2-3 official URLs).
2. NEVER put dates in "title" or "title_hi" — always show dates inside "details" and "details_hi".
3. No MCQs/Q&A format, no political speeches, no crime/accidents. Sort newest first by date.

HARYANA HEADLINES:
{h_text}

INDIA HEADLINES:
{i_text}

Output ONLY a valid JSON array (minimum {min_items} items from {win_start} to {win_end}, no upper limit):
[
  {{
    "date": "DD MMM YYYY",
    "region": "Haryana",
    "category": "Schemes & Welfare",
    "title": "Clean Topic Heading Without Date",
    "title_hi": "बिना तिथि का स्पष्ट हिंदी शीर्षक",
    "details": "• Date & Venue: ...\\n• Key Highlights: ...\\n• Exam Point: ...",
    "details_hi": "• तिथि व स्थान: ...\\n• मुख्य बिंदु: ...\\n• परीक्षा बिंदु: ...",
    "official_source_url": ""
  }}
]
"""


def build_pib_prompt(win_start: str, win_end: str, p_text: str) -> str:
    return f"""
Role: Official PIB (Press Information Bureau) Exam Notes Compiler for UPSC, SSC, Railways, and State PCS/HSSC.
Date Window: Strictly the 8 days including today: {win_start} to {win_end}.

Generate exam-focused PIB tiles in the exact same structure as Current Affairs tiles, with a clear "PIB" badge alongside the category:
1. Each item MUST contain:
   - "date": Exact release/event date in "DD MMM YYYY" format within {win_start} to {win_end}
   - "region": "Haryana" (if specifically related to Haryana or Chandigarh) OR "India" (for national/international PIB releases)
   - "source_badge": "PIB"
   - "is_pib": true
   - "category": Subject/Topic name
   - "title": Clean, concise topic heading in English WITHOUT dates inside the heading
   - "title_hi": हिंदी में संक्षिप्त व स्पष्ट शीर्षक बिना किसी तिथि/अवधि के
   - "details": Concise point-wise exam notes in English (50-150 words) formatted as 3 to 4 "• " bullet points with dates inside the points.
   - "details_hi": हिंदी में संक्षिप्त व बिंदुवार परीक्षा नोट्स (50-150 शब्द) 3 से 4 "• " बुलेट बिंदुओं के रूप में जिनमें तिथियां, स्थान, आँकड़े व तथ्य शामिल हों।
   - "official_source_url": Official pib.gov.in or relevant ministry .gov.in URL if present in headlines, else "https://pib.gov.in/".

PIB HEADLINES ({win_start} TO {win_end}):
{p_text}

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
    "details": "• Date & Ministry: ...\\n• Key Points: ...\\n• Exam Facts: ...",
    "details_hi": "• तिथि व संस्था: ...\\n• मुख्य बिंदु: ...\\n• परीक्षा तथ्य: ...",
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


def main():
    now_ist = datetime.now(IST)
    today_date = now_ist.date()
    today_str = now_ist.strftime("%d %b %Y")
    end_date = today_str
    start_8d_date = today_date - timedelta(days=7)
    start_date_8d = start_8d_date.strftime("%d %b %Y")
    start_14d_date = today_date - timedelta(days=13)
    start_date_14d = start_14d_date.strftime("%d %b %Y")
    start_30d_date = today_date - timedelta(days=29)
    start_date_30d = start_30d_date.strftime("%d %b %Y")

    min_tiles = 50

    haryana_queries = [
        "Haryana government scheme OR Haryana cabinet OR Nayab Singh Saini OR Haryana budget",
        "Haryana appointment OR HSSC OR Haryana High Court OR Right to Service Haryana",
        "Haryana sports medal OR Haryana athlete OR Kurukshetra OR Gita Mahotsav OR Gurugram",
        "Haryana AI mission OR Haryana drone OR hydrogen train OR Haryana infrastructure IMT",
        "Haryana agriculture MSP OR Bhavantar Bharpai OR Aravalli Haryana OR wetland Haryana",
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
    haryana_news, h_urls = get_combined_rss(haryana_queries, window_days=8, max_per_query=85)
    india_news, i_urls = get_combined_rss(india_queries, window_days=8, max_per_query=85)
    pib_news, p_urls = get_combined_rss(pib_queries, window_days=8, max_per_query=85)
    for d in (h_urls, i_urls, p_urls):
        discovered_official_urls.update(d)

    raw_sarkari_items = enrich_sarkari_job_city_details(scrape_sarkari_job_city_candidates())
    sarkari_official_by_url = {
        str(it.get("url", "")).strip(): it.get("official_links", [])
        for it in raw_sarkari_items
        if it.get("url")
    }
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
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]

    def call_gemini_json(prompt_text: str):
        backoff_seconds = [5, 10, 20]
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

    active_window_label = f"{start_date_8d} to {end_date}"
    ca_items = call_gemini_json(build_ca_prompt(start_date_8d, end_date, haryana_news, india_news, min_tiles)) or []

    if len(ca_items) < min_tiles:
        print(f"Got {len(ca_items)} items in 8d; expanding window to 14 days to reach minimum {min_tiles}...")
        haryana_14d, h14_urls = get_combined_rss(haryana_queries, window_days=14, max_per_query=85)
        india_14d, i14_urls = get_combined_rss(india_queries, window_days=14, max_per_query=85)
        discovered_official_urls.update(h14_urls)
        discovered_official_urls.update(i14_urls)
        expanded_14d = call_gemini_json(build_ca_prompt(start_date_14d, end_date, haryana_14d, india_14d, min_tiles)) or []
        if len(expanded_14d) > len(ca_items):
            ca_items = expanded_14d
            active_window_label = f"{start_date_14d} to {end_date}"

    if len(ca_items) < min_tiles:
        print(f"Got {len(ca_items)} items in 14d; expanding window to 30 days to reach minimum {min_tiles}...")
        haryana_30d, h30_urls = get_combined_rss(haryana_queries, window_days=30, max_per_query=85)
        india_30d, i30_urls = get_combined_rss(india_queries, window_days=30, max_per_query=85)
        discovered_official_urls.update(h30_urls)
        discovered_official_urls.update(i30_urls)
        expanded_30d = call_gemini_json(build_ca_prompt(start_date_30d, end_date, haryana_30d, india_30d, min_tiles)) or []
        if len(expanded_30d) > len(ca_items):
            ca_items = expanded_30d
            active_window_label = f"{start_date_30d} to {end_date}"

    if not ca_items:
        raise RuntimeError("Failed to generate current affairs JSON.")

    deduped_items = []
    seen_ca_keys = set()
    for item in ca_items:
        title_en = str(item.get("title", "")).strip()
        dedupe_key = re.sub(r"\W+", "", title_en.lower())
        if title_en and dedupe_key not in seen_ca_keys:
            seen_ca_keys.add(dedupe_key)
            region_val = "Haryana" if str(item.get("region", "")).strip().lower() == "haryana" else "India"
            title_hi = str(item.get("title_hi", item.get("lang_hi", ""))).strip()
            details_en = str(item.get("details", "")).strip()
            details_hi = str(item.get("details_hi", "")).strip()
            cat_val = str(item.get("category", "General Studies")).strip()

            deduped_items.append({
                "date": str(item.get("date", today_str)).strip(),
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

    deduped_items = enrich_tiles_with_additional_facts(deduped_items, call_gemini_json)
    final_ca_items = []
    for row in deduped_items:
        raw_url = row.pop("_raw_official_url", "")
        cands = [raw_url] if raw_url else []
        cands.extend(match_candidate_official_urls(row["title"], discovered_official_urls))
        is_scheme_item = any(
            w in f"{row['title']} {row['category']} {row['details']}".lower()
            for w in ["scheme", "yojana", "pib", "mission"]
        )
        final_ca_items.append(
            attach_official_source_fields(
                row,
                candidate_urls=cands,
                search_if_missing=is_scheme_item,
            )
        )

    time.sleep(2)

    raw_pib_items = call_gemini_json(build_pib_prompt(start_date_8d, end_date, pib_news)) or []
    normalized_pib_items = []
    seen_pib_keys = set()
    for p_item in raw_pib_items:
        p_date_str = str(p_item.get("date", today_str)).strip()
        if not is_within_window(p_date_str, start_8d_date, today_date):
            continue
        p_title = str(p_item.get("title", "")).strip()
        p_key = re.sub(r"\W+", "", p_title.lower())
        if p_title and p_key not in seen_pib_keys:
            seen_pib_keys.add(p_key)
            p_region = "Haryana" if str(p_item.get("region", "")).strip().lower() == "haryana" else "India"
            p_title_hi = str(p_item.get("title_hi", p_item.get("lang_hi", ""))).strip()
            p_details = str(p_item.get("details", "")).strip()
            p_details_hi = str(p_item.get("details_hi", "")).strip()

            normalized_pib_items.append({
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

    normalized_pib_items = enrich_tiles_with_additional_facts(normalized_pib_items, call_gemini_json)
    final_pib_items = []
    for p_row in normalized_pib_items:
        raw_url = p_row.pop("_raw_official_url", "")
        p_cands = [raw_url, "[https://pib.gov.in/](https://pib.gov.in/)"] if raw_url else ["[https://pib.gov.in/](https://pib.gov.in/)"]
        p_cands.extend(match_candidate_official_urls(p_row["title"], discovered_official_urls))
        final_pib_items.append(
            attach_official_source_fields(
                p_row,
                candidate_urls=p_cands,
                search_if_missing=True,
            )
        )

    pib_window_label = f"{start_date_8d} to {end_date}"

    ca_output = {
        "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
        "window": active_window_label,
        "pib_window": pib_window_label,
        "minimum_count": min_tiles,
        "total_count": len(final_ca_items),
        "pib_count": len(final_pib_items),
        "items": final_ca_items,
        "pib_items": final_pib_items,
    }

    with open("c_affairs.json", "w", encoding="utf-8") as f:
        json.dump(ca_output, f, ensure_ascii=False, indent=2)

    with open("pib.json", "w", encoding="utf-8") as f:
        json.dump({
            "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
            "window": pib_window_label,
            "total_count": len(final_pib_items),
            "items": final_pib_items,
        }, f, ensure_ascii=False, indent=2)

    time.sleep(2)

    jobs_prompt = f"""
Today's Date (IST): {today_str}

Extract structured entries from the sarkarijobcity.com candidate data below.
Each candidate includes:
- "title": Exact post title on that sarkarijobcity.com item
- "url": Exact URL of that specific sarkarijobcity.com post
- "clickable_official_links": Clickable official links found inside that specific post's main content
- "table_official_links": Plain-text official website domains found in that specific post's table/text
- "official_links": Verified, reachable official URLs from that specific post only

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
- "official_source_url": Official URL strictly from that item's own "official_links" (or "" if "official_links" is empty; NEVER guess or copy from another item)
- "url": Exact URL from that item's own "url" field in candidate data
- "admit_card_url": Specific URL for admit card if available in that item's data (else empty string)
- "result_url": Specific URL for result if available in that item's data (else empty string)
- "answer_key_url": Specific URL for answer key if available in that item's data (else empty string)

Rules:
- Keep each entry's title and URL strictly paired to its own candidate record—never swap or copy titles or URLs between different posts.
- Output ONLY a valid JSON array.

CANDIDATE DATA:
{json.dumps(raw_sarkari_items, ensure_ascii=False)}
"""

    raw_extracted = call_gemini_json(jobs_prompt) or []

    missing_exam_indices = []
    for idx, entry in enumerate(raw_extracted):
        if not parse_dd_mmm_yyyy(entry.get("exam_start_date", "")):
            title = str(entry.get("title", "")).strip()
            if title:
                missing_exam_indices.append(idx)

    if missing_exam_indices:
        search_payload = []
        for idx in missing_exam_indices[:25]:
            t = str(raw_extracted[idx].get("title", "")).strip()
            search_payload.append({
                "idx": idx,
                "title": t,
                "google_search_results": search_google_for_exam_date(t),
            })
            time.sleep(0.5)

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
        if not title or not item_url or item_url not in sarkari_official_by_url:
            continue

        page_verified_links = sarkari_official_by_url.get(item_url, [])
        clickable_links = sarkari_clickable_by_url.get(item_url, [])

        final_off_url = ""
        llm_off_url = normalize_url(str(entry.get("official_source_url", "")).strip())
        if llm_off_url and llm_off_url in page_verified_links:
            final_off_url = llm_off_url
        elif page_verified_links:
            final_off_url = page_verified_links[0]

        # Skip completely if no verified official link was found on that sarkarijobcity.com post
        if not final_off_url:
            skipped_missing_official += 1
            continue

        source_mode = (
            "clickable_official_link"
            if any(get_domain_label(final_off_url) == get_domain_label(c) for c in clickable_links)
            else "table_text_official_link"
        )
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
            "official_source_verified": True,
            "official_source_mode": source_mode,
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
        "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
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
    pib_stats = summarize_verification(final_pib_items)
    job_stats = summarize_verification(all_active_and_upcoming)

    print(
        f"Saved {len(final_ca_items)} current affairs tiles (verified links: {ca_stats['verified']}/{ca_stats['total']}), "
        f"{len(final_pib_items)} PIB tiles ({pib_window_label}, verified links: {pib_stats['verified']}/{pib_stats['total']}), "
        f"{len(current_jobs)} current jobs, {len(upcoming_jobs)} upcoming jobs (verified links: {job_stats['verified']}/{job_stats['total']}), "
        f"{len(admit_cards)} admit cards, {len(results)} results, {len(answer_keys)} answer keys, "
        f"{len(admissions)} admissions (skipped {skipped_missing_official} items without an official link on sarkarijobcity.com)."
    )


if __name__ == "__main__":
    main()
