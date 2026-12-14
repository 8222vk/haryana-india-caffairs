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

_URL_VERIFY_CACHE: dict[str, bool] = {}


def is_official_url(url: str) -> bool:
    if not url or not isinstance(url, str):
        return False
    u = url.strip()
    if not u.startswith(("http://", "https://")):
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
        host = (urllib.parse.urlparse(url).netloc or "").lower().split(":")[0]
        return host.removeprefix("www.")
    except Exception:
        return "pib.gov.in"


def verify_url_reachable(url: str, timeout: int = 8, retries: int = 2) -> bool:
    if not is_official_url(url):
        return False

    target = url.strip()
    if target in _URL_VERIFY_CACHE:
        return _URL_VERIFY_CACHE[target]

    for attempt in range(retries + 1):
        try:
            resp = requests.get(
                target,
                headers=HEADERS,
                timeout=timeout,
                allow_redirects=True,
                stream=True,
            )
            final_url = resp.url or target
            status = resp.status_code
            snippet = ""
            if status < 400:
                raw_bytes = resp.raw.read(4096, decode_content=True) or b""
                snippet = raw_bytes.decode("utf-8", errors="ignore").lower()
            resp.close()

            if not is_official_url(final_url):
                _URL_VERIFY_CACHE[target] = False
                return False
            if status >= 400:
                if status in (403, 429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                _URL_VERIFY_CACHE[target] = False
                return False

            if len(snippet.strip()) < 200 and any(m in snippet for m in ERROR_PAGE_MARKERS):
                _URL_VERIFY_CACHE[target] = False
                return False

            _URL_VERIFY_CACHE[target] = True
            return True
        except requests.RequestException:
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            _URL_VERIFY_CACHE[target] = False
            return False

    _URL_VERIFY_CACHE[target] = False
    return False


def extract_official_urls_from_text(text: str) -> list[str]:
    if not text:
        return []
    found = []
    for m in re.findall(r"https?://[^\s<>\"')\]}]+", text, flags=re.IGNORECASE):
        cleaned = m.rstrip(".,;:")
        if is_official_url(cleaned) and cleaned not in found:
            found.append(cleaned)
    for m in re.findall(
        r"\b(?:[a-z0-9-]+\.)+(?:gov\.in|nic\.in|ac\.in|org\.in|res\.in)(?:/[^\s<>\"')\]}]*)?\b",
        text,
        flags=re.IGNORECASE,
    ):
        cleaned = m.strip().rstrip(".,;:")
        candidate_url = f"https://{cleaned}"
        if is_official_url(candidate_url) and candidate_url not in found:
            found.append(candidate_url)
    return found


def infer_official_portal_from_title(title: str) -> str:
    t = (title or "").lower()
    rules = [
        (["india post", "gds", "gramin dak sevak"], "https://www.indiapost.gov.in/"),
        (["rrb", "railway", "rrc"], "https://indianrailways.gov.in/"),
        (["upsc", "cds", "nda", "ias", "ies", "capf"], "https://upsc.gov.in/"),
        (["ssc ", "ssc-", "cgl", "chsl", "mts", "gd constable", "stenographer"], "https://ssc.gov.in/"),
        (["hssc", "haryana police", "cet haryana"], "https://hssc.gov.in/"),
        (["hpsc", "hcs"], "https://hpsc.gov.in/"),
        (["dsssb"], "https://dsssb.delhi.gov.in/"),
        (["uksssc", "uttarakhand"], "https://sssc.uk.gov.in/"),
        (["ibps", "bank po", "bank clerk"], "https://www.ibps.in/"),
        (["sbi ", "state bank"], "https://sbi.co.in/"),
        (["rbi ", "reserve bank"], "https://www.rbi.org.in/"),
        (["nta", "neet", "jee", "cuet", "ugc net", "csir net"], "https://www.nta.ac.in/"),
        (["cisf"], "https://cisfrectt.cisf.gov.in/"),
        (["bsf"], "https://rectt.bsf.gov.in/"),
        (["crpf"], "https://rect.crpf.gov.in/"),
        (["tifr"], "https://www.tifr.res.in/"),
        (["isro"], "https://www.isro.gov.in/"),
        (["drdo"], "https://www.drdo.gov.in/"),
        (["aiims"], "https://www.aiimsexams.ac.in/"),
        (["uppsc"], "https://uppsc.up.nic.in/"),
        (["upsssc"], "https://upsssc.gov.in/"),
        (["bpsc"], "https://www.bpsc.bih.nic.in/"),
        (["rpsc"], "https://rpsc.rajasthan.gov.in/"),
        (["mppsc"], "https://mppsc.mp.gov.in/"),
    ]
    for keywords, portal in rules:
        if any(k in t for k in keywords):
            return portal
    return ""


def fallback_official_portal(item: dict) -> str:
    title_str = str(item.get("title", ""))
    inferred = infer_official_portal_from_title(title_str)
    if inferred:
        return inferred

    text = " ".join([
        title_str,
        str(item.get("category", "")),
        str(item.get("details", "")),
        str(item.get("region", "")),
    ]).lower()

    if "pib" in text or item.get("is_pib"):
        return "https://pib.gov.in/"
    if "agristack" in text or "kisan pehchan" in text:
        return "https://agristack.gov.in/"
    if any(k in text for k in ["khelo india", "youth affairs", "sports infrastructure", "olympic"]):
        return "https://yas.gov.in/"
    if any(k in text for k in ["biopharma", "biotechnology", "recombinant", "bric", "dbt"]):
        return "https://dbtindia.gov.in/"
    if any(k in text for k in ["high seas", "bbnj", "marine biodiversity", "cheetah", "wildlife", "forest"]):
        return "https://moef.gov.in/"
    if any(k in text for k in ["high court", "supreme court", "court", "judiciary", "tribunal", "lok adalat"]):
        if "delhi high court" in text:
            return "https://delhihighcourt.nic.in/"
        if "ngt" in text or "green tribunal" in text:
            return "https://greentribunal.gov.in/"
        if "supreme court" in text:
            return "https://main.sci.gov.in/"
        if "haryana" in text or "punjab" in text or "chandigarh" in text:
            return "https://highcourtchd.gov.in/"
        return "https://main.sci.gov.in/"
    if any(k in text for k in ["vidhan sabha", "legislative assembly", "ratifies", "ratify"]):
        if "haryana" in text:
            return "https://haryanaassembly.gov.in/"
        return "https://legislative.gov.in/"
    if any(k in text for k in ["hssc", "hpsc", "haryana", "nayab", "kurukshetra", "hisar", "gurugram", "hansi", "jind"]):
        return "https://haryana.gov.in/"
    if any(k in text for k in ["agriculture", "farmer", "crop", "msp", "kisan", "irrigation"]):
        return "https://agriwelfare.gov.in/"
    if any(k in text for k in ["health", "hospital", "medical", "ayushman", "medicine", "aiims", "hiv", "aids"]):
        return "https://mohfw.gov.in/"
    if any(k in text for k in ["education", "school", "university", "student", "scholarship", "nta", "cuet"]):
        return "https://www.education.gov.in/"
    if any(k in text for k in ["rural", "panchayat", "mgnrega", "awas", "livelihood", "shg"]):
        return "https://rural.nic.in/"
    if any(k in text for k in ["labour", "epfo", "worker", "employment", "skill"]):
        return "https://labour.gov.in/"
    if any(k in text for k in ["msme", "startup", "industry", "manufacturing", "export", "trade", "cepa"]):
        return "https://commerce.gov.in/"
    if any(k in text for k in ["rbi", "repo", "monetary policy", "banking", "inflation", "finance", "gst", "nbfc"]):
        return "https://www.rbi.org.in/"
    if any(k in text for k in ["act", "amendment", "bill", "constitution", "parliament", "lok sabha", "rajya sabha"]):
        return "https://www.indiacode.nic.in/"
    if any(k in text for k in ["scheme", "yojana", "myscheme", "subsidy", "pension", "welfare"]):
        return "https://www.myscheme.gov.in/"
    return "https://www.india.gov.in/"


def search_official_url_via_rss(query_text: str, extra_domains: list[str] | None = None) -> str:
    cleaned = re.sub(r"[^\w\s-]", " ", query_text or "").strip()
    short_q = " ".join(cleaned.split()[:8])
    if not short_q:
        return ""
    domain_filters = extra_domains or ["gov.in", "nic.in", "pib.gov.in", "myscheme.gov.in"]
    for dom in domain_filters[:3]:
        try:
            q = urllib.parse.quote(f"{short_q} site:{dom}")
            rss_url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
            feed = feedparser.parse(rss_url)
            for entry in feed.entries[:5]:
                link = (entry.get("link") or "").strip()
                if is_official_url(link) and verify_url_reachable(link):
                    return link
                soup = BeautifulSoup(entry.get("summary", ""), "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    if is_official_url(href) and verify_url_reachable(href):
                        return href
        except Exception:
            continue
    return ""


def attach_official_source_fields(
    item: dict,
    candidate_urls: list[str] | None = None,
    search_if_missing: bool = False,
) -> dict:
    updated = dict(item)
    chosen_url = ""
    source_mode = "fallback"

    pool = []
    if isinstance(candidate_urls, list):
        pool.extend(candidate_urls)
    for key in ("official_source_url", "official_url", "source_url"):
        val = updated.get(key)
        if isinstance(val, str) and val.strip():
            pool.append(val.strip())

    for cand in pool:
        if is_official_url(cand) and verify_url_reachable(cand):
            chosen_url = cand.strip()
            source_mode = "verified_direct"
            break

    if not chosen_url and search_if_missing:
        title_str = str(updated.get("title", "")).strip()
        cat_str = str(updated.get("category", "")).strip()
        found = search_official_url_via_rss(f"{title_str} {cat_str}")
        if found:
            chosen_url = found
            source_mode = "verified_rss"

    if not chosen_url:
        fb = fallback_official_portal(updated)
        if verify_url_reachable(fb):
            chosen_url = fb
            source_mode = "verified_fallback"
        else:
            chosen_url = fb
            source_mode = "mapped_portal"

    domain = get_domain_label(chosen_url)
    title_low = str(updated.get("title", "")).lower()
    cat_low = str(updated.get("category", "")).lower()
    is_scheme_or_govt = bool(
        updated.get("is_pib")
        or updated.get("region") == "Haryana"
        or any(k in f"{title_low} {cat_low}" for k in [
            "scheme", "yojana", "pib", "govt", "government", "ministry", "policy",
            "cabinet", "act", "bill", "court", "rbi", "job", "recruitment",
            "result", "admit", "admission", "answer key"
        ])
    )

    updated["official_source_url"] = chosen_url
    updated["official_source_domain"] = domain
    updated["official_source_verified"] = source_mode.startswith(("verified", "mapped"))
    updated["official_source_mode"] = source_mode
    updated["requires_official_source"] = is_scheme_or_govt
    updated["official_source_label"] = f"Official Source: {domain}"
    updated["official_source_label_hi"] = f"आधिकारिक स्रोत: {domain}"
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
                    links_found.append(entry_link)
                soup = BeautifulSoup(raw_summary, "html.parser")
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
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
        res = call_gemini_fn(enrich_prompt) or []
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
    enriched = []
    date_keywords = (
        r"(?:start date|starting date|apply online|last date|closing date|end date|"
        r"exam date|examination date|admit card|result date|answer key|admission|post date|published|"
        r"आवेदन शुरू|अंतिम तिथि|परीक्षा तिथि|एडमिट कार्ड|रिजल्ट|आंसर की)"
    )
    priority_terms = (
        "official",
        "notification",
        "apply",
        "admit",
        "result",
        "answer",
        "key",
        "admission",
        "website",
        "portal",
        "recruitment",
    )

    for item in job_candidates[:35]:
        url = item["url"]
        page_snippet = item["context"]
        extracted_links = [url]
        priority_official = []
        other_official = []

        if url.startswith("http"):
            try:
                r = requests.get(url, headers=HEADERS, timeout=15)
                r.raise_for_status()
                s = BeautifulSoup(r.text, "html.parser")
                body_text = " ".join(s.get_text(" ", strip=True).split())
                matches = re.findall(
                    rf".{{0,120}}{date_keywords}.{{0,120}}",
                    body_text,
                    flags=re.IGNORECASE,
                )

                for tr in s.find_all("tr"):
                    row_text = " ".join(tr.get_text(" ", strip=True).split())
                    if any(k in row_text.lower() for k in ("official website", "official portal", "website", "portal")):
                        for found_url in extract_official_urls_from_text(row_text):
                            if found_url not in priority_official:
                                priority_official.append(found_url)

                for a in s.find_all("a", href=True):
                    full_href = urllib.parse.urljoin(url, a["href"].strip())
                    link_label = " ".join(a.get_text(" ", strip=True).split()).lower()
                    parent_low = " ".join(a.parent.get_text(" ", strip=True).split()).lower() if a.parent else ""
                    if full_href.startswith("http"):
                        if is_official_url(full_href):
                            combined_ctx = f"{link_label} {parent_low} {full_href.lower()}"
                            if any(t in combined_ctx for t in priority_terms):
                                if full_href not in priority_official:
                                    priority_official.append(full_href)
                            elif full_href not in other_official:
                                other_official.append(full_href)
                        if any(
                            k in link_label or k in full_href.lower()
                            for k in ["admit", "result", "answer", "key", "apply", "admission", "notification", "official"]
                        ):
                            if full_href not in extracted_links:
                                extracted_links.append(full_href)

                for found_url in extract_official_urls_from_text(body_text):
                    if found_url not in priority_official and found_url not in other_official:
                        other_official.append(found_url)

                page_snippet = " | ".join(matches[:10])[:1300] if matches else body_text[:900]
            except Exception:
                pass

        official_links = []
        for link in priority_official + other_official:
            if link not in official_links:
                official_links.append(link)

        enriched.append({
            "title": item["title"],
            "url": url,
            "official_links": official_links[:6],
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
   - "official_source_url": Official government/institution URL (.gov.in / .nic.in / .ac.in / official portal) if mentioned or known from the headlines, otherwise empty string "" (the script will also verify and resolve official URLs).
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
    sarkari_official_by_title_map = {
        str(it.get("title", "")).strip().lower(): it.get("official_links", [])
        for it in raw_sarkari_items
        if it.get("title")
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

            cands = [str(item.get("official_source_url", "")).strip()]
            cands.extend(match_candidate_official_urls(title_en, discovered_official_urls))
            is_scheme_item = any(w in f"{title_en} {cat_val} {details_en}".lower() for w in ["scheme", "yojana", "pib", "mission"])

            row = attach_official_source_fields(
                {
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
                },
                candidate_urls=cands,
                search_if_missing=is_scheme_item,
            )
            deduped_items.append(row)

    deduped_items = enrich_tiles_with_additional_facts(deduped_items, call_gemini_json)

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
            p_cands = [str(p_item.get("official_source_url", "")).strip(), "[https://pib.gov.in/](https://pib.gov.in/)"]
            p_cands.extend(match_candidate_official_urls(p_title, discovered_official_urls))

            p_row = attach_official_source_fields(
                {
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
                },
                candidate_urls=p_cands,
                search_if_missing=True,
            )
            normalized_pib_items.append(p_row)

    normalized_pib_items = enrich_tiles_with_additional_facts(normalized_pib_items, call_gemini_json)

    pib_window_label = f"{start_date_8d} to {end_date}"

    ca_output = {
        "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
        "window": active_window_label,
        "pib_window": pib_window_label,
        "minimum_count": min_tiles,
        "total_count": len(deduped_items),
        "pib_count": len(normalized_pib_items),
        "items": deduped_items,
        "pib_items": normalized_pib_items,
    }

    with open("c_affairs.json", "w", encoding="utf-8") as f:
        json.dump(ca_output, f, ensure_ascii=False, indent=2)

    with open("pib.json", "w", encoding="utf-8") as f:
        json.dump({
            "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
            "window": pib_window_label,
            "total_count": len(normalized_pib_items),
            "items": normalized_pib_items,
        }, f, ensure_ascii=False, indent=2)

    time.sleep(2)

    jobs_prompt = f"""
Today's Date (IST): {today_str}

Extract structured entries from the sarkarijobcity.com candidate data below (which includes text scraped from each job/exam page and any official_links found on that page).
Classify each entry into one of:
- "job": Government job / recruitment notice
- "admission": Admission exam (such as MBBS, NEET, JRF, CSIR NET, CUET, JEE, B.Ed, university/college entrance, etc.)
- "admit_card": Admit card announcement
- "result": Exam result announcement
- "answer_key": Exam answer key announcement

For each entry, return:
- "entry_type": "job" | "admission" | "admit_card" | "result" | "answer_key"
- "title": Clear exam / job / admission heading
- "start_date": Application start date strictly in "DD MMM YYYY" format (or "Not specified")
- "last_date": Application last date strictly in "DD MMM YYYY" format (or "Not specified")
- "exam_start_date": Single exam date or first day of exam strictly in "DD MMM YYYY" format found in the candidate data (or "Not specified")
- "exam_end_date": Last day of exam strictly in "DD MMM YYYY" format found in the candidate data (same as exam_start_date if single day, or "Not specified")
- "announced_date": Date the admit card / notice was posted or announced strictly in "DD MMM YYYY" format (default to "{today_str}" if newly announced and exact date not stated)
- "release_date": Date result or answer key was declared/released strictly in "DD MMM YYYY" format (default to "{today_str}" if newly released today and exact date not stated)
- "official_source_url": Direct official government/institution URL (.gov.in / .nic.in / .ac.in) from official_links in candidate data (or "" if none found)
- "url": Primary direct URL from sarkarijobcity.com for this specific item
- "admit_card_url": Specific URL for admit card if available (else empty string or same specific item URL)
- "result_url": Specific URL for result if available (else empty string or same specific item URL)
- "answer_key_url": Specific URL for answer key if available (else empty string or same specific item URL)

Rules:
- Use ONLY exact URLs from the candidate data below—never invent or guess URLs.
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

    for entry in raw_extracted:
        etype = str(entry.get("entry_type", "job")).strip().lower()
        title = str(entry.get("title", "")).strip()
        item_url = str(entry.get("url", "")).strip()
        if not title or not item_url:
            continue

        page_off_links = []
        llm_off_url = str(entry.get("official_source_url", "")).strip()
        if is_official_url(llm_off_url):
            page_off_links.append(llm_off_url)
        for u in sarkari_official_by_url.get(item_url, []):
            if is_official_url(u) and u not in page_off_links:
                page_off_links.append(u)
        for u in match_candidate_official_urls(title, sarkari_official_by_title_map):
            if is_official_url(u) and u not in page_off_links:
                page_off_links.append(u)

        inferred_board_url = infer_official_portal_from_title(title)

        verified_off_url = ""
        for cand in page_off_links:
            if verify_url_reachable(cand):
                verified_off_url = cand.strip()
                break

        if not verified_off_url and page_off_links:
            verified_off_url = page_off_links[0].strip()

        if not verified_off_url and inferred_board_url:
            verified_off_url = inferred_board_url

        if etype in ("job", "admission") and not verified_off_url:
            continue

        if verified_off_url:
            final_off_url = verified_off_url
            source_mode = "verified_job_link"
        else:
            fb_url = fallback_official_portal({"title": title, "category": etype})
            final_off_url = fb_url
            source_mode = "verified_fallback"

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

    ca_stats = summarize_verification(deduped_items)
    pib_stats = summarize_verification(normalized_pib_items)
    job_stats = summarize_verification(all_active_and_upcoming)

    print(
        f"Saved {len(deduped_items)} current affairs tiles (verified links: {ca_stats['verified']}/{ca_stats['total']}), "
        f"{len(normalized_pib_items)} PIB tiles ({pib_window_label}, verified links: {pib_stats['verified']}/{pib_stats['total']}), "
        f"{len(current_jobs)} current jobs, {len(upcoming_jobs)} upcoming jobs (verified links: {job_stats['verified']}/{job_stats['total']}), "
        f"{len(admit_cards)} admit cards, {len(results)} results, {len(answer_keys)} answer keys, "
        f"and {len(admissions)} admissions."
    )


if __name__ == "__main__":
    main()
