import html
from pathlib import Path
from playwright.sync_api import sync_playwright

MAX_EXTRA_FACTS = 2


def _badges_html(post: dict, lang_badge: str) -> str:
    badges = [lang_badge]
    for key in ("date", "label", "category", "kind_label"):
        val = (post.get(key) or "").strip()
        if val:
            badges.append(val)
    return "".join(f'<span class="badge">{html.escape(b)}</span>' for b in badges)


def _format_paragraphs_html(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return "<p></p>"
    out = []
    for ln in lines:
        escaped = html.escape(ln)
        if ln.startswith(("•", "-", "➤", "*")):
            out.append(f'<div class="bullet">{escaped}</div>')
        else:
            out.append(f"<p>{escaped}</p>")
    return "\n".join(out)


def _styles(variant: str) -> str:
    if variant == "qa":
        h1_size = "54px"
        h1_lh = "1.24"
        body_size = "38px"
        body_lh = "1.42"
        ans_size = "46px"
        ans_lh = "1.34"
        fact_size = "38px"
        fact_lh = "1.42"
        box_title_size = "26px"
        badge_size = "24px"
        card_pad = "32px 34px"
        box_pad = "24px 28px"
        footer_size = "24px"
        wrap_min_h = "1350px"
    else:
        h1_size = "44px"
        h1_lh = "1.26"
        body_size = "31px"
        body_lh = "1.42"
        ans_size = "34px"
        ans_lh = "1.38"
        fact_size = "30px"
        fact_lh = "1.42"
        box_title_size = "23px"
        badge_size = "22px"
        card_pad = "28px 32px"
        box_pad = "20px 24px"
        footer_size = "22px"
        wrap_min_h = "0px"

    return f"""
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    background: #f4f6f9;
    font-family: "Noto Sans", "Noto Sans Devanagari", Arial, sans-serif;
    color: #111827;
    width: 1080px;
    overflow: visible;
  }}
  .wrap {{
    padding: 28px;
    width: 1080px;
    min-height: {wrap_min_h};
    display: flex;
  }}
  .card {{
    background: #ffffff;
    border: 1px solid #dbe2ea;
    border-radius: 18px;
    padding: {card_pad};
    width: 100%;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .content {{
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
  }}
  .badges {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 20px;
  }}
  .badge {{
    background: #eef2ff;
    color: #1e3a8a;
    font-weight: 600;
    font-size: {badge_size};
    padding: 7px 15px;
    border-radius: 999px;
  }}
  h1 {{
    margin: 0 0 22px 0;
    font-size: {h1_size};
    line-height: {h1_lh};
    color: #0f172a;
    word-break: break-word;
  }}
  h2 {{
    margin: 0 0 12px 0;
    font-size: 28px;
    color: #1e3a8a;
  }}
  p, .bullet {{
    margin: 0 0 14px 0;
    font-size: {body_size};
    line-height: {body_lh};
    word-break: break-word;
  }}
  p:last-child, .bullet:last-child {{
    margin-bottom: 0;
  }}
  .box {{
    border-left: 7px solid #2563eb;
    background: #f8fafc;
    padding: {box_pad};
    border-radius: 12px;
    margin-bottom: 20px;
    display: flex;
    flex-direction: column;
    justify-content: center;
  }}
  .box:last-child {{
    margin-bottom: 0;
  }}
  .box.ans {{
    border-left-color: #16a34a;
    background: #f0fdf4;
  }}
  .box.facts {{
    border-left-color: #d97706;
    background: #fffbeb;
    flex: 1 1 auto;
  }}
  .box-title {{
    font-size: {box_title_size};
    font-weight: 700;
    letter-spacing: 0.03em;
    color: #1d4ed8;
    margin-bottom: 12px;
  }}
  .box.ans .box-title {{
    color: #15803d;
  }}
  .box.facts .box-title {{
    color: #b45309;
  }}
  .card .box.ans p,
  .card .box.ans .bullet {{
    font-size: {ans_size};
    line-height: {ans_lh};
    font-weight: 700;
  }}
  .card .box.facts p,
  .card .box.facts .bullet {{
    font-size: {fact_size};
    line-height: {fact_lh};
    font-weight: 500;
    margin-bottom: 18px;
  }}
  .card .box.facts p:last-child,
  .card .box.facts .bullet:last-child {{
    margin-bottom: 0;
  }}
  .divider {{
    height: 1px;
    background: #e2e8f0;
    margin: 20px 0;
  }}
  .footer {{
    display: flex;
    justify-content: space-between;
    margin-top: 22px;
    padding-top: 14px;
    border-top: 1px solid #e5e7eb;
    font-size: {footer_size};
    font-weight: 600;
    color: #4b5563;
  }}
"""


def _build_detailed_single_html(post: dict) -> str:
    is_hi = post.get("lang") == "hi"
    lang_badge = "HI / हिन्दी" if is_hi else "EN / English"
    title = (post.get("title_hi") if is_hi else post.get("title_en")) or ""
    body = (post.get("details_hi") if is_hi else post.get("details_en")) or ""
    section_label = "परीक्षा नोट्स • मुख्य तथ्य" if is_hi else "EXAM NOTES • GS FACTS"

    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>{_styles("detailed")}</style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <div class="content">
        <div class="badges">{_badges_html(post, lang_badge)}</div>
        <h1>{html.escape(title)}</h1>
        <div class="box">
          <div class="box-title">{html.escape(section_label)}</div>
          {_format_paragraphs_html(body)}
        </div>
      </div>
      <div class="footer">
        <span>Up to Date - Current Affairs</span>
      </div>
    </div>
  </div>
</body>
</html>"""


def _build_qa_single_html(post: dict) -> str:
    is_hi = post.get("lang") == "hi"
    lang_badge = "HI / हिन्दी" if is_hi else "EN / English"
    question = (post.get("title_hi") if is_hi else post.get("title_en")) or ""
    answer = (post.get("answer_hi") if is_hi else post.get("answer_en")) or ""
    facts = (post.get("facts_hi") if is_hi else post.get("facts_en")) or []
    ans_label = "उत्तर" if is_hi else "ANSWER"
    facts_label = "अतिरिक्त तथ्य" if is_hi else "ADDITIONAL FACTS"

    facts_html = ""
    if facts:
        bullets = "\n".join(f'<div class="bullet">➤ {html.escape(f)}</div>' for f in facts[:MAX_EXTRA_FACTS])
        facts_html = f"""
        <div class="box facts">
          <div class="box-title">{html.escape(facts_label)}</div>
          {bullets}
        </div>"""

    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>{_styles("qa")}</style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <div class="content">
        <div class="badges">{_badges_html(post, lang_badge)}</div>
        <h1>{html.escape(question)}</h1>
        <div class="box ans">
          <div class="box-title">{html.escape(ans_label)}</div>
          <p>{html.escape(answer)}</p>
        </div>
        {facts_html}
      </div>
      <div class="footer">
        <span>Up to Date - Current Affairs</span>
      </div>
    </div>
  </div>
</body>
</html>"""


def _build_qa_bilingual_html(post: dict) -> str:
    facts_en = post.get("facts_en") or []
    facts_hi = post.get("facts_hi") or []
    facts_en_html = "\n".join(f'<div class="bullet">➤ {html.escape(f)}</div>' for f in facts_en[:MAX_EXTRA_FACTS])
    facts_hi_html = "\n".join(f'<div class="bullet">➤ {html.escape(f)}</div>' for f in facts_hi[:MAX_EXTRA_FACTS])

    facts_section = ""
    if facts_en_html or facts_hi_html:
        facts_section = f"""
        <div class="box facts">
          <div class="box-title">ADDITIONAL FACTS / अतिरिक्त तथ्य</div>
          {facts_en_html}
          {facts_hi_html}
        </div>"""

    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>{_styles("qa")}</style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <div class="content">
        <div class="badges">{_badges_html(post, "EN / HI")}</div>
        <h2>ENGLISH</h2>
        <h1>{html.escape(post.get("title_en") or "")}</h1>
        <div class="box ans">
          <div class="box-title">ANSWER</div>
          <p>{html.escape(post.get("answer_en") or "")}</p>
        </div>
        <div class="divider"></div>
        <h2>हिन्दी (HINDI)</h2>
        <h1>{html.escape(post.get("title_hi") or "")}</h1>
        <div class="box ans">
          <div class="box-title">उत्तर</div>
          <p>{html.escape(post.get("answer_hi") or "")}</p>
        </div>
        {facts_section}
      </div>
      <div class="footer">
        <span>Up to Date - Current Affairs</span>
      </div>
    </div>
  </div>
</body>
</html>"""


def render_post_tiles(post: dict, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in post["id"])
    out_path = out_dir / f"{safe_id}.png"

    kind = post.get("kind")
    if kind == "detailed_single":
        html_content = _build_detailed_single_html(post)
    elif kind == "qa_single":
        html_content = _build_qa_single_html(post)
    else:
        html_content = _build_qa_bilingual_html(post)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
        page.set_content(html_content, wait_until="networkidle")
        card_locator = page.locator(".wrap").first
        card_locator.screenshot(path=str(out_path))
        browser.close()

    return [out_path]
