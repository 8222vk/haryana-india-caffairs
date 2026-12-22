import html
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE_CSS = """
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 36px;
  width: 1080px;
  background: #eef2f7;
  font-family: "Noto Sans", "Noto Sans Devanagari", sans-serif;
  color: #111827;
}
.card {
  background: #ffffff;
  border: 1.5px solid #cbd5e1;
  border-radius: 22px;
  padding: 34px;
  box-shadow: 0 10px 28px rgba(15, 23, 42, 0.08);
}
.badges {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 22px;
}
.badge {
  padding: 7px 14px;
  border-radius: 999px;
  font-size: 20px;
  font-weight: 700;
  background: #e0e7ff;
  color: #3730a3;
}
.badge.lang {
  background: #0f172a;
  color: #ffffff;
}
.lang-heading {
  font-size: 21px;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #1d4ed8;
  margin-bottom: 10px;
}
.headline {
  font-size: 32px;
  line-height: 1.36;
  font-weight: 700;
  margin-bottom: 18px;
  color: #0f172a;
}
.box {
  border-radius: 14px;
  padding: 20px 24px;
  margin-top: 14px;
  font-size: 26px;
  line-height: 1.48;
  white-space: pre-line;
}
.answer {
  background: #ecfdf5;
  border-left: 7px solid #16a34a;
}
.facts {
  background: #fff7ed;
  border-left: 7px solid #ea580c;
}
.notes {
  background: #f8fafc;
  border-left: 7px solid #2563eb;
}
.label {
  font-size: 20px;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  margin-bottom: 8px;
  color: #1e293b;
}
.fact-row {
  margin-top: 8px;
}
.divider {
  margin: 28px 0;
  border: 0;
  border-top: 2px dashed #cbd5e1;
}
.footer {
  margin-top: 24px;
  padding-top: 14px;
  border-top: 1px solid #e2e8f0;
  font-size: 19px;
  color: #475569;
  display: flex;
  justify-content: space-between;
  gap: 16px;
}
"""


def _screenshot_html(doc: str, out_path: Path, browser) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
    try:
        page.set_content(doc, wait_until="load")
        page.locator(".card").screenshot(path=str(out_path))
    finally:
        page.close()
    return out_path


def _badge_row(post: dict, extra_badges: list[tuple[str, str]] | None = None) -> str:
    badges: list[tuple[str, str]] = []
    if extra_badges:
        badges.extend(extra_badges)
    for val in (post.get("date"), post.get("label"), post.get("category"), post.get("kind_label")):
        if val:
            badges.append(("", str(val)))
    spans = [
        f'<span class="badge{" lang" if cls == "lang" else ""}">{html.escape(text)}</span>'
        for cls, text in badges
    ]
    return f'<div class="badges">{"".join(spans)}</div>'


def _facts_box(label: str, facts: list[str]) -> str:
    if not facts:
        return ""
    rows = "".join(f'<div class="fact-row">➤ {html.escape(f)}</div>' for f in facts[:3])
    return f'<div class="box facts"><div class="label">{html.escape(label)}</div>{rows}</div>'


def _render_qa_single_card(post: dict, out_path: Path, footer: str, browser) -> Path:
    q_en = html.escape(post.get("title_en") or "")
    a_en = html.escape(post.get("answer_en") or "")
    facts_en_html = _facts_box("Additional Facts", post.get("facts_en") or [])

    q_hi = html.escape(post.get("title_hi") or "")
    a_hi = html.escape(post.get("answer_hi") or "")
    facts_hi_html = _facts_box("अतिरिक्त तथ्य (Additional Facts)", post.get("facts_hi") or [])

    doc = f"""<!doctype html>
<html>
<head><meta charset="utf-8"><style>{BASE_CSS}</style></head>
<body>
  <div class="card">
    {_badge_row(post, [("lang", "EN / HI")])}

    <div class="lang-heading">English</div>
    <div class="headline">{q_en}</div>
    <div class="box answer"><div class="label">Answer</div>{a_en}</div>
    {facts_en_html}

    <hr class="divider">

    <div class="lang-heading">हिन्दी (Hindi)</div>
    <div class="headline">{q_hi}</div>
    <div class="box answer"><div class="label">उत्तर</div>{a_hi}</div>
    {facts_hi_html}

    <div class="footer">
      <span>{html.escape(footer)}</span>
      <span>Verify on .gov.in / .nic.in</span>
    </div>
  </div>
</body>
</html>"""
    return _screenshot_html(doc, out_path, browser)


def _render_detailed_lang_card(post: dict, lang: str, out_path: Path, footer: str, browser) -> Path:
    is_hi = lang == "hi"
    lang_badge = "HI / हिन्दी" if is_hi else "EN / English"
    notes_label = "परीक्षा नोट्स • मुख्य तथ्य" if is_hi else "Exam Notes • GS Facts"
    title = html.escape((post.get("title_hi") if is_hi else post.get("title_en")) or "")
    details = html.escape((post.get("details_hi") if is_hi else post.get("details_en")) or "")

    doc = f"""<!doctype html>
<html>
<head><meta charset="utf-8"><style>{BASE_CSS}</style></head>
<body>
  <div class="card">
    {_badge_row(post, [("lang", lang_badge)])}
    <div class="headline">{title}</div>
    <div class="box notes"><div class="label">{html.escape(notes_label)}</div>{details}</div>
    <div class="footer">
      <span>{html.escape(footer)}</span>
      <span>Verify on .gov.in / .nic.in</span>
    </div>
  </div>
</body>
</html>"""
    return _screenshot_html(doc, out_path, browser)


def render_post_tiles(post: dict, out_dir: Path, footer_brand: str = "Up to Date - Current Affairs") -> list[Path]:
    """
    - Q&A: 1 card with EN (Question, Answer, Additional Facts) then HI (प्रश्न, उत्तर, अतिरिक्त तथ्य).
    - Detailed: 2 cards (1 English, 1 Hindi).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    post_id_safe = post["id"].replace(":", "_")
    tiles: list[Path] = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            if post.get("kind") == "qa":
                tiles.append(
                    _render_qa_single_card(post, out_dir / f"{post_id_safe}_qa.png", footer_brand, browser)
                )
            else:
                tiles.append(
                    _render_detailed_lang_card(post, "en", out_dir / f"{post_id_safe}_en.png", footer_brand, browser)
                )
                tiles.append(
                    _render_detailed_lang_card(post, "hi", out_dir / f"{post_id_safe}_hi.png", footer_brand, browser)
                )
        finally:
            browser.close()

    return tiles
