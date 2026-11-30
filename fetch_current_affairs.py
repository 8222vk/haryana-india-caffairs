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

# 2. Fetch Free Live News via Google News RSS (Last 7 Days)
def get_rss_headlines(query, limit=30):
    encoded_q = urllib.parse.quote(f"{query} when:7d")
    url = f"https://news.google.com/rss/search?q={encoded_q}&hl=en-IN&gl=IN&ceid=IN:en"
    feed = feedparser.parse(url)
    items = []
    for entry in feed.entries[:limit]:
        pub_date = entry.get("published", "")
        items.append(f"- [{pub_date}] {entry.title}")
    return "\n".join(items)

haryana_news = get_rss_headlines("Haryana government OR HSSC OR Haryana scheme OR Haryana sports OR Haryana project", 35)
india_news = get_rss_headlines("India cabinet OR ISRO OR DRDO OR RBI OR India awards OR India sports OR PIB India", 40)

# 3. Build the Strict Extraction Prompt
prompt = f"""
Role: Exam-Focused Current Affairs Extractor for Haryana & India (HSSC, HCS, SSC, UPSC, Railways).

Date Window: Strictly between {start_date} and {end_date}.
Using ONLY the verified headlines provided below, extract:
- 8 to 10 key exam-relevant updates for "Haryana"
- 10 to 12 key exam-relevant updates for "India"

Allowed Topics ONLY:
- Haryana: Schemes, Appointments, Awards, Sports, Infrastructure, Health & Edu, Tech & AI, Agri & Env, Festivals, Rankings, District Firsts.
- India: Schemes, Appointments, Defence & Space, International, Economy, Awards, Sports, Tech & AI, Agri & Env, Days, Rankings.

Strict Rules:
1. NO Q&A/MCQs, NO political speeches, NO crime/accidents, NO gossip.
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
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
models_to_try = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]

response_text = None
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
        response_text = response.text
        print(f"Success with {model_name}!")
        break
    except Exception as e:
        print(f"{model_name} failed ({e}), trying next fallback...")
        time.sleep(3)

if not response_text:
    raise RuntimeError("All free Gemini models are temporarily busy.")

# 5. Validate & Save to c_affairs.json
data = json.loads(response_text)

output = {
    "last_updated_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
    "window": f"{start_date} to {end_date}",
    "items": data
}

with open("c_affairs.json", "w", encoding="utf-8") as f:
    json.dump(output, f, ensure_ascii=False, indent=2)

print(f"Successfully updated c_affairs.json with {len(data)} tiles.")
