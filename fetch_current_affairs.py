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
today_str = now_ist.strftime("%d %b %Y")
end_date = (now_ist - timedelta(days=1)).strftime("%d %b %Y")
start_date = (now_ist - timedelta(days=7)).strftime("%d %b %Y")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}


def get_combined_rss(queries: list[str], max_per_query: int = 60) -> str:
    seen_titles = set()
    items = []
    for q in queries:
        encoded_q = urllib.parse.quote(f"{q} when:7d")
        url = f"https://news.google.com/rss/search?q={encoded_q}&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(url)
        for entry in feed.entries[:max_per_query]:
            raw_title = entry.get("title", "").strip()
            clean_key = raw_title.rsplit(" - ", 1)[0].lower().strip()
            if raw_title and clean_key not in seen_titles:
                seen_titles.add(clean_key)
                pub_date = entry.get("published", "")
                items.append(f"- [{pub_date}] {raw_title}")
    return "\n".join(items) if items else "- No headlines fetched."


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
    for item in job_candidates[:20]:
        url = item["url"]
        page_snippet = item["context"]
        if url.startswith("https://parikshasarathi.com/"):
            try:
                r = requests.get(url, headers=HEADERS, timeout=15)
                r.raise_for_status()
                s = BeautifulSoup(r.text, "html.parser")
                body_text = " ".join(s.get_text(" ", strip=True).split())
                matches = re.findall(
                    r".{0,90}(?:start date|starting date|apply online|last date|closing date|end date|आवेदन शुरू|अंतिम तिथि).{0,90}",
                    body_text,
                    flags=re.IGNORECASE,
                )
                if matches:
                    page_snippet = " | ".join(matches[:6])[:900]
                else:
                    page_snippet = body_text[:700]
            except Exception:
                pass
        enriched.append({
            "title": item["title"],
            "url": url,
            "snippet": page_snippet,
        })
    return enriched


haryana_queries = [
    "Haryana government OR Haryana cabinet OR Haryana scheme OR Nayab Singh Saini",
    "Haryana appointment OR HSSC OR Haryana High Court OR Haryana award",
    "Haryana sports OR Haryana medal OR Haryana infrastructure OR Haryana project",
    "Haryana education OR Haryana health OR Haryana agriculture OR Haryana district",
]

india_queries = [
    "India Union Cabinet OR government scheme OR India appointment OR Supreme Court",
    "ISRO OR DRDO OR Indian Navy OR Indian Army OR military exercise",
    "India summit OR PM Modi visit OR India MoU OR RBI OR India economy",
    "India award OR India sports medal OR Ramsar OR India ranking index",
]

haryana_news = get_combined_rss(haryana_queries, max_per_query=60)
india_news = get_combined_rss(india_queries, max_per_query=60)
raw_jobs = enrich_job_dates(scrape_pariksha_sarathi_candidates())

api_key = os.environ.get("GEMINI_API_KEY")
if not api_key:
    raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

client = genai.Client(api_key=api_key)
models_to_try = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]


def call_gemini_json(prompt_text: str):
    for model_name in models_to_try:
        try:
            print(f"Trying {model_name}...")
            response = client.models.generate_content(
                model=model_name,
                contents=prompt_text,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            parsed = json.loads((response.text or "").strip())
            if isinstance(parsed, list) and len(parsed) > 0:
                return parsed
        except Exception as e:
            print(f"{model_name} error: {e}")
            time.sleep(3)
    return None


# 1. Current Affairs JSON (all weekly events)
ca_prompt = f"""
Role: Exam-Focused Current Affairs Extractor for Haryana & India (HSSC, HCS, SSC, UPSC, Railways).
Date Window: Strictly between {start_date} and {end_date}.

Extract ALL verified, exam-relevant updates for Haryana and India from the headlines below.
- Do not cap at a fixed count; include every distinct important update from the 7-day window.
- Keep Haryana and India event details accurate (names, places, figures, dates).
- NO Q&A/MCQs, NO political speeches, NO crime/accidents.
- Max 15-18 words per English "title", and a concise Hindi "lang_hi".
- Sort newest first by date (DD MMM YYYY).

HARYANA HEADLINES:
{haryana_news}

INDIA HEADLINES:
{india_news}

Output ONLY a valid JSON array:
[
  {{
    "date": "DD MMM YYYY",
    "title": "Short factual update in English.",
    "lang_hi": "हिंदी में संक्षिप्त तथ्यात्मक अपडेट।"
  }}
]
"""

ca_items = call_gemini_json(ca_prompt)
if not ca_items:
    raise RuntimeError("Failed to generate current affairs JSON.")

ca_output = {
    "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
    "window": f"{start_date} to {end_date}",
    "total_count": len(ca_items),
    "items": ca_items,
}

with open("c_affairs.json", "w", encoding="utf-8") as f:
    json.dump(ca_output, f, ensure_ascii=False, indent=2)

# 2. Government Jobs JSON from parikshasarathi.com (Active Window & Standardized Dates)
jobs_prompt = f"""
Today's Date (IST): {today_str}

Extract active/latest government job listings from the ParikshaSarathi data below.
For each job, return:
- "title": Clear job heading/name
- "start_date": Application start date strictly in "DD MMM YYYY" format (e.g., "15 Nov 2026"). If not explicitly found, use "{today_str}".
- "last_date": Application last date strictly in "DD MMM YYYY" format (e.g., "15 Dec 2026"). If not specified, use "Not specified".
- "url": Exact URL from the candidate item pointing to the job page on parikshasarathi.com

Rules:
- Exclude jobs whose "last_date" has already passed before {today_str}.
- Output ONLY a valid JSON array:
[
  {{
    "title": "Job heading",
    "start_date": "DD MMM YYYY",
    "last_date": "DD MMM YYYY",
    "url": "https://parikshasarathi.com/..."
  }}
]

CANDIDATE DATA:
{json.dumps(raw_jobs, ensure_ascii=False)}
"""

job_items = call_gemini_json(jobs_prompt) or []

jobs_output = {
    "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
    "source": "https://parikshasarathi.com/",
    "total_count": len(job_items),
    "jobs": job_items,
}

with open("jobs.json", "w", encoding="utf-8") as f:
    json.dump(jobs_output, f, ensure_ascii=False, indent=2)

print(f"Saved {len(ca_items)} current affairs tiles and {len(job_items)} jobs.")
