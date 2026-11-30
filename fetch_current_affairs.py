import os
import json
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
import feedparser
from google import genai
from google.genai import types

# 1. Calculate Rolling 7-Day Window in IST (UTC+5:30)
IST = timezone(timedelta(hours=5, minutes=30))
now_ist = datetime.now(IST)
end_date = (now_ist - timedelta(days=1)).strftime("%d %b %Y")      # Yesterday
start_date = (now_ist - timedelta(days=7)).strftime("%d %b %Y")    # 7 days ago


# 2. Fetch & Deduplicate Live News Across Multiple Topic Feeds (Last 7 Days)
def get_combined_rss(queries: list[str], max_per_query: int = 60) -> str:
    seen_titles = set()
    items = []
    for q in queries:
        encoded_q = urllib.parse.quote(f"{q} when:7d")
        url = f"https://news.google.com/rss/search?q={encoded_q}&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(url)
        for entry in feed.entries[:max_per_query]:
            raw_title = entry.get("title", "").strip()
            # Strip publisher suffix ("Headline - Publisher") for cleaner deduplication
            clean_key = raw_title.rsplit(" - ", 1)[0].lower().strip()
            if raw_title and clean_key not in seen_titles:
                seen_titles.add(clean_key)
                pub_date = entry.get("published", "")
                items.append(f"- [{pub_date}] {raw_title}")
    return "\n".join(items) if items else "- No headlines fetched."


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

# 3. Build the Uncapped Extraction Prompt
prompt = f"""
Role: Exam-Focused Current Affairs Extractor for Haryana & India (HSSC, HCS, SSC, UPSC, Railways).

Date Window: Strictly between {start_date} and {end_date}.

Task:
Extract ALL verified, exam-relevant updates for BOTH "Haryana" and "India" from the headlines below.
- DO NOT stop at a fixed number of items. Include EVERY distinct, important update from the entire 7-day window.
- Merge duplicate headlines that refer to the exact same news event into one single tile.

Allowed Topics ONLY:
- Haryana: Schemes, Appointments, Awards, Sports, Infrastructure, Health & Edu, Tech & AI, Agri & Env, Festivals, Rankings, District Firsts.
- India: Schemes, Appointments, Defence & Space, International, Economy, Awards, Sports, Tech & AI, Agri & Env, Days, Rankings.

Strict Rules:
1. NO Q&A/MCQs, NO political speeches/allegations, NO crime/accidents/murders, NO gossip.
2. Max 15–18 words per headline ("title"). Include exact figures, names, and locations.
3. Provide accurate Hindi translation in "lang_hi".
4. Format "date" strictly as "DD MMM YYYY" (e.g., "{end_date}").
5. Sort the final JSON array by date descending (newest first).

HARYANA HEADLINES:
{haryana_news}

INDIA HEADLINES:
{india_news}

Output ONLY a valid JSON array matching this schema:
[
  {{
    "date": "DD MMM YYYY",
    "scope": "Haryana",
    "category": "Schemes",
    "title": "Short 1-sentence factual update in English.",
    "lang_hi": "हिंदी में संक्षिप्त 1-वाक्य तथ्यात्मक अपडेट।"
  }}
]
"""

# 4. Call Gemini API with Automatic Free-Tier Fallback Models
api_key = os.environ.get("GEMINI_API_KEY")
if not api_key:
    raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

client = genai.Client(api_key=api_key)
models_to_try = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]

data = None
for model_name in models_to_try:
    try:
        print(f"Trying model: {model_name}...")
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.2,
            ),
        )
        raw_text = (response.text or "").strip()
        parsed = json.loads(raw_text)
        if not isinstance(parsed, list) or len(parsed) == 0:
            raise ValueError("Model returned an empty or non-list JSON payload.")
        data = parsed
        print(f"Success with {model_name}! ({len(data)} total tiles)")
        break
    except Exception as e:
        print(f"{model_name} failed ({e}), trying next fallback...")
        time.sleep(3)

if not data:
    raise RuntimeError("All free Gemini models failed or returned invalid JSON.")

# 5. Save to c_affairs.json
output = {
    "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
    "window": f"{start_date} to {end_date}",
    "total_count": len(data),
    "items": data,
}

with open("c_affairs.json", "w", encoding="utf-8") as f:
    json.dump(output, f, ensure_ascii=False, indent=2)

print(f"Successfully updated c_affairs.json with {len(data)} tiles.")
