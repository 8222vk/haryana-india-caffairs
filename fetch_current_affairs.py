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
now_ist = datetime.now(IST)
today_date = now_ist.date()
today_str = now_ist.strftime("%d %b %Y")
end_date = (now_ist - timedelta(days=1)).strftime("%d %b %Y")
start_date_7d = (now_ist - timedelta(days=7)).strftime("%d %b %Y")
start_date_14d = (now_ist - timedelta(days=14)).strftime("%d %b %Y")
start_date_30d = (now_ist - timedelta(days=30)).strftime("%d %b %Y")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}

# Verified milestone & key-date exam reference cards to always include alongside live updates
ANCHOR_MILESTONE_ITEMS = [
    {
        "date": "23 Sep 2018",
        "region": "India",
        "category": "Schemes & Welfare",
        "title": "Ayushman Bharat Yojana (PM-JAY) — Launched 23 September 2018",
        "title_hi": "आयुष्मान भारत योजना लागू — 23 सितंबर 2018",
        "details": (
            "Launched on 23 September 2018 in Ranchi, Jharkhand, Ayushman Bharat Pradhan Mantri Jan Arogya Yojana "
            "(PM-JAY) provides health insurance coverage of up to ₹5 lakh per family per year for secondary and tertiary "
            "care hospitalization. Implemented by the National Health Authority (NHA) in a 60:40 Centre-State funding ratio "
            "(90:10 for Himalayan and North-Eastern states), it covers bottom 50% vulnerable families and has been "
            "expanded to senior citizens aged 70 years and above. Exam Point: Key health scheme for UPSC, SSC, and HSSC/HCS."
        ),
        "details_hi": (
            "आयुष्मान भारत योजना (PM-JAY) 23 सितंबर 2018 को रांची, झारखंड से लागू की गई। इसके तहत माध्यमिक और तृतीयक "
            "अस्पताल में भर्ती के लिए प्रति परिवार प्रति वर्ष ₹5 लाख तक का स्वास्थ्य बीमा कवर दिया जाता है। राष्ट्रीय स्वास्थ्य "
            "प्राधिकरण (NHA) द्वारा संचालित इस केंद्र प्रायोजित योजना में केंद्र व राज्यों की हिस्सेदारी सामान्यतः 60:40 "
            "(पूर्वोत्तर व हिमालयी राज्यों में 90:10) है, और इसका विस्तार 70 वर्ष व उससे अधिक आयु के वरिष्ठ नागरिकों तक "
            "भी किया गया है। परीक्षा बिंदु: स्वास्थ्य, सामाजिक सुरक्षा और सरकारी योजनाओं से जुड़ा महत्वपूर्ण तथ्य।"
        ),
        "lang_hi": "आयुष्मान भारत योजना लागू — 23 सितंबर 2018",
    },
    {
        "date": "31 Jan 2026",
        "region": "Haryana",
        "category": "Art, Culture & Heritage",
        "title": "39th Surajkund International Crafts Mela — 31 Jan to 15 Feb 2026, Faridabad",
        "title_hi": "39वां सूरजकुंड महोत्सव — 31 जनवरी से 15 फरवरी 2026, सूरजकुंड, फरीदाबाद",
        "details": (
            "The 39th Surajkund International Crafts Mela was held from 31 January to 15 February 2026 at Surajkund, "
            "Faridabad, Haryana. Inaugurated at the start of the festival, the event celebrated Indian handicrafts, "
            "handlooms, folk arts, and cultural heritage under the Atmanirbhar Bharat spirit with international "
            "participation and partner/theme highlights. Exam Point: Surajkund Mela began in 1987 and is a high-frequency "
            "Haryana art and culture topic in HSSC and HCS exams."
        ),
        "details_hi": (
            "39वें सूरजकुंड महोत्सव का आयोजन 31 जनवरी से 15 फरवरी 2026 तक सूरजकुंड, फरीदाबाद (हरियाणा) में किया गया। "
            "इस मेले में देश-विदेश के शिल्पकारों, हस्तशिल्प, हथकरघा, लोककला और सांस्कृतिक परंपराओं को आत्मनिर्भर भारत "
            "की भावना के साथ प्रस्तुत किया गया। परीक्षा बिंदु: सूरजकुंड मेले की शुरुआत 1987 में हुई थी और फरीदाबाद का यह "
            "अंतरराष्ट्रीय शिल्प मेला HSSC व HCS परीक्षाओं के लिए अत्यंत महत्वपूर्ण है।"
        ),
        "lang_hi": "39वां सूरजकुंड महोत्सव — 31 जनवरी से 15 फरवरी 2026, सूरजकुंड, फरीदाबाद",
    },
]


def get_combined_rss(queries: list[str], window_days: int = 7, max_per_query: int = 75) -> str:
    seen_titles = set()
    items = []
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
                summary = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text(" ", strip=True)[:240]
                items.append(f"- [{pub_date}] {raw_title} | Context: {summary}")
    return "\n".join(items) if items else "- No headlines fetched."


def parse_dd_mmm_yyyy(date_text: str):
    if not date_text or date_text.strip().lower() in ("not specified", "n/a", "none", ""):
        return None
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(date_text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def scrape_pariksha_sarathi_candidates() -> list[dict]:
    urls_to_check = [
        "https://parikshasarathi.com/",
        "https://parikshasarathi.com/category/latest-jobs/",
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
                href = a["href"].strip()
                if not href.startswith("https://parikshasarathi.com/"):
                    continue
                if any(skip in href for skip in ["/category/", "/tag/", "/page/", "/author/", "#"]):
                    continue
                if len(title) < 12 or href in seen_links:
                    continue
                parent_text = " ".join(a.parent.get_text(" ", strip=True).split()) if a.parent else title
                seen_links.add(href)
                candidates.append({
                    "title": title,
                    "url": href,
                    "context": parent_text[:400],
                })
        except Exception as e:
            print(f"Warning scraping {page_url}: {e}")

    try:
        rss_url = "https://news.google.com/rss/search?q=site:parikshasarathi.com&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(rss_url)
        for entry in feed.entries[:25]:
            link = entry.get("link", "").strip()
            title = entry.get("title", "").rsplit(" - ", 1)[0].strip()
            if title and link and link not in seen_links:
                seen_links.add(link)
                candidates.append({
                    "title": title,
                    "url": link,
                    "context": entry.get("summary", "")[:300],
                })
    except Exception as e:
        print(f"Warning fetching ParikshaSarathi RSS: {e}")

    return candidates[:45]


def enrich_job_dates(job_candidates: list[dict]) -> list[dict]:
    enriched = []
    for item in job_candidates[:25]:
        url = item["url"]
        page_snippet = item["context"]
        if url.startswith("https://parikshasarathi.com/"):
            try:
                r = requests.get(url, headers=HEADERS, timeout=15)
                r.raise_for_status()
                s = BeautifulSoup(r.text, "html.parser")
                body_text = " ".join(s.get_text(" ", strip=True).split())
                matches = re.findall(
                    r".{0,90}(?:start date|starting date|apply online|last date|closing date|end date|notification|आवेदन शुरू|अंतिम तिथि).{0,90}",
                    body_text,
                    flags=re.IGNORECASE,
                )
                page_snippet = " | ".join(matches[:6])[:900] if matches else body_text[:700]
            except Exception:
                pass
        enriched.append({
            "title": item["title"],
            "url": url,
            "snippet": page_snippet,
        })
    return enriched


haryana_queries = [
    "Haryana government scheme OR Haryana cabinet OR Nayab Singh Saini OR Haryana budget",
    "Haryana appointment OR HSSC OR Haryana High Court OR Right to Service Haryana",
    "Haryana sports medal OR Haryana athlete OR Surajkund OR Gita Mahotsav OR Rakhigarhi",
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

haryana_news = get_combined_rss(haryana_queries, window_days=7, max_per_query=75)
india_news = get_combined_rss(india_queries, window_days=7, max_per_query=75)
raw_jobs = enrich_job_dates(scrape_pariksha_sarathi_candidates())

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


def build_ca_prompt(win_start: str, win_end: str, h_text: str, i_text: str) -> str:
    return f"""
Role: Exam-Oriented General Studies & Current Affairs Compiler (RWA GS Sudha, Drishti IAS, HSSC, HCS, SSC, UPSC style).
Date Window: Strictly between {win_start} and {win_end}.

Count Requirement: Include AT LEAST 40 verified, exam-focused Current Affairs items (include every distinct exam-relevant update without cutting off at an upper cap). Cover both Haryana-specific and National/International GS topics:
- History, Archaeology & Heritage
- Geography, Rivers, Dams, Wildlife, National Parks, Ramsar Sites & Environment
- Indian Polity, Constitution, Governance, Bills, Judiciary & Administrative Reforms
- Economy, Budget, GST, Banking, Schemes & Welfare Initiatives
- Science, Space, Defence, AI, Drones, Clean Energy & Digital Governance
- Art, Culture, Festivals, GI Tags, Books/Authors, Awards, Appointments, Rankings & Sports

CRITICAL STRUCTURE & WORD COUNT RULES (MUST FOLLOW):
1. Each item MUST contain:
   - "date": Exact relevant date or date range in "DD MMM YYYY" format (e.g., "23 Sep 2018" or "31 Jan - 15 Feb 2026")
   - "region": "Haryana" (if the news/scheme/event is specifically related to Haryana or Chandigarh) OR "India" (for national/international news)
   - "category": Subject/Topic name
   - "title": Crisp, exam-style topic heading including key date/place when relevant (e.g., "Ayushman Bharat Yojana — Launched 23 September 2018")
   - "title_hi": हिंदी में परीक्षा उपयोगी शीर्षक जिसमें महत्वपूर्ण तिथि/स्थान शामिल हों (जैसे: "आयुष्मान भारत योजना लागू — 23 सितंबर 2018")
   - "details": Concise yet complete exam explanation in English (typically 50-120 words, and up to 200+ words only when needed for dense multi-point updates) covering why in news, exact dates/figures/places, and static GS relevance.
   - "details_hi": हिंदी में परीक्षा उपयोगी व्याख्या (आमतौर पर 50-120 शब्द, और अधिक तथ्यों वाले विषयों में आवश्यकतानुसार 200+ शब्द तक, पर संक्षिप्त व स्पष्ट) जिसमें तिथि, मुख्य बिंदु, आँकड़े, स्थान और परीक्षा उपयोगी तथ्य शामिल हों।
2. No MCQs/Q&A format, no political speeches, no crime/accidents. Sort newest first by date.

HARYANA HEADLINES:
{h_text}

INDIA HEADLINES:
{i_text}

Output ONLY a valid JSON array (minimum 40 items, no upper limit):
[
  {{
    "date": "DD MMM YYYY",
    "region": "Haryana",
    "category": "Schemes & Welfare",
    "title": "Exam Heading with Date/Place",
    "title_hi": "तिथि/स्थान सहित हिंदी शीर्षक",
    "details": "Clear exam explanation (50-120 words default; up to 200+ words if needed).",
    "details_hi": "स्पष्ट व संक्षिप्त हिंदी व्याख्या (आमतौर पर 50-120 शब्द; आवश्यकतानुसार 200+ शब्द तक)।"
  }}
]
"""


active_window_label = f"{start_date_7d} to {end_date}"
ca_items = call_gemini_json(build_ca_prompt(start_date_7d, end_date, haryana_news, india_news)) or []

if len(ca_items) < 40:
    print(f"Got {len(ca_items)} items in 7d; expanding window to 14 days...")
    haryana_14d = get_combined_rss(haryana_queries, window_days=14, max_per_query=75)
    india_14d = get_combined_rss(india_queries, window_days=14, max_per_query=75)
    expanded_14d = call_gemini_json(build_ca_prompt(start_date_14d, end_date, haryana_14d, india_14d)) or []
    if len(expanded_14d) > len(ca_items):
        ca_items = expanded_14d
        active_window_label = f"{start_date_14d} to {end_date}"

if len(ca_items) < 40:
    print(f"Got {len(ca_items)} items in 14d; expanding window to 30 days to meet minimum 40...")
    haryana_30d = get_combined_rss(haryana_queries, window_days=30, max_per_query=75)
    india_30d = get_combined_rss(india_queries, window_days=30, max_per_query=75)
    expanded_30d = call_gemini_json(build_ca_prompt(start_date_30d, end_date, haryana_30d, india_30d)) or []
    if len(expanded_30d) > len(ca_items):
        ca_items = expanded_30d
        active_window_label = f"{start_date_30d} to {end_date}"

if not ca_items and not ANCHOR_MILESTONE_ITEMS:
    raise RuntimeError("Failed to generate current affairs JSON.")

combined_raw_items = list(ca_items) + ANCHOR_MILESTONE_ITEMS

deduped_items = []
seen_ca_keys = set()
for item in combined_raw_items:
    title_en = str(item.get("title", "")).strip()
    dedupe_key = re.sub(r"\W+", "", title_en.lower())
    if title_en and dedupe_key not in seen_ca_keys:
        seen_ca_keys.add(dedupe_key)
        region_val = "Haryana" if str(item.get("region", "")).strip().lower() == "haryana" else "India"
        title_hi = str(item.get("title_hi", item.get("lang_hi", ""))).strip()
        details_en = str(item.get("details", "")).strip()
        details_hi = str(item.get("details_hi", "")).strip()
        deduped_items.append({
            "date": str(item.get("date", today_str)).strip(),
            "region": region_val,
            "category": str(item.get("category", "General Studies")).strip(),
            "title": title_en,
            "title_hi": title_hi,
            "details": details_en,
            "details_hi": details_hi,
            "lang_hi": title_hi,
        })

ca_output = {
    "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
    "window": active_window_label,
    "minimum_count": 40,
    "total_count": len(deduped_items),
    "items": deduped_items,
}

with open("c_affairs.json", "w", encoding="utf-8") as f:
    json.dump(ca_output, f, ensure_ascii=False, indent=2)

time.sleep(2)

# 2. Government Jobs JSON (Current Jobs + Upcoming Jobs; exclude expired jobs)
jobs_prompt = f"""
Today's Date (IST): {today_str}

Extract active ("current") and upcoming ("upcoming") government job & online application listings from the ParikshaSarathi data below.
For each job, return:
- "title": Clear job heading/name
- "start_date": Application start date strictly in "DD MMM YYYY" format (e.g., "15 Nov 2026"). If not explicitly found, use "{today_str}".
- "last_date": Application last date strictly in "DD MMM YYYY" format (e.g., "15 Dec 2026"). If not specified, use "Not specified".
- "url": Exact URL from the candidate item pointing to the job page on parikshasarathi.com

Rules:
- Exclude jobs whose "last_date" has already passed before {today_str}.
- Include both jobs currently open to apply and jobs whose application start date is on or after {today_str}.
- Output ONLY a valid JSON array:
[
  {{
    "title": "Job heading",
    "start_date": "DD MMM YYYY",
    "last_date": "DD MMM YYYY",
    "url": "[https://parikshasarathi.com/](https://parikshasarathi.com/)..."
  }}
]

CANDIDATE DATA:
{json.dumps(raw_jobs, ensure_ascii=False)}
"""

raw_extracted_jobs = call_gemini_json(jobs_prompt) or []

current_jobs = []
upcoming_jobs = []

for job in raw_extracted_jobs:
    s_dt = parse_dd_mmm_yyyy(job.get("start_date", ""))
    l_dt = parse_dd_mmm_yyyy(job.get("last_date", ""))
    if l_dt and l_dt < today_date:
        continue

    job_copy = dict(job)
    if s_dt and s_dt > today_date:
        job_copy["status"] = "upcoming"
        upcoming_jobs.append(job_copy)
    else:
        job_copy["status"] = "current"
        current_jobs.append(job_copy)

all_active_and_upcoming = current_jobs + upcoming_jobs

jobs_output = {
    "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
    "source": "[https://parikshasarathi.com/](https://parikshasarathi.com/)",
    "total_count": len(all_active_and_upcoming),
    "current_count": len(current_jobs),
    "upcoming_count": len(upcoming_jobs),
    "jobs": all_active_and_upcoming,
    "current_jobs": current_jobs,
    "upcoming_jobs": upcoming_jobs,
}

with open("jobs.json", "w", encoding="utf-8") as f:
    json.dump(jobs_output, f, ensure_ascii=False, indent=2)

print(
    f"Saved {len(deduped_items)} current affairs tiles (no upper cap, min 40), "
    f"{len(current_jobs)} current jobs, and {len(upcoming_jobs)} upcoming jobs."
)
