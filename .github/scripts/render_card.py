import html
from pathlib import Path
from playwright.sync_api import sync_playwright

MAX_EXTRA_FACTS = 2

# Facebook's maximum supported long edge is 2048px; 4:5 portrait (1638x2048) is the
# tallest aspect ratio displayed uncropped in both mobile and desktop Feeds.
CANVAS_WIDTH = 1638
CANVAS_HEIGHT = 2048
MAX_PNG_BYTES = 980 * 1024  # Meta recommends PNG <= 1MB to avoid harsh recompression

# Clear space reserved at the bottom so no content sits under Facebook mobile UI overlays
# (caption/author/reactions) or slight edge crops. Brand name lives in the top bar instead.
WRAP_PAD_TOP = 24
WRAP_PAD_SIDE = 24
WRAP_PAD_BOTTOM = 24
CARD_PAD_TOP = 32
CARD_PAD_SIDE = 42
CARD_PAD_BOTTOM = 196  # ~220px total below content box (~10.7% of 2048px), ~250px+ below last text line


def _badges_html(post: dict, lang_badge: str) -> str:
    badges = [lang_badge]
    for key in ("date", "label", "category", "kind_label"):
        val = (post.get(key) or "").strip()
        if val:
            badges.append(val)
    return "".join(f'<span class="badge">{html.escape(b)}</span>' for b in badges)


def _header_html(post: dict, lang_badge: str) -> str:
    return f"""
        <div class="top-bar">
          <div class="badges">{_badges_html(post, lang_badge)}</div>
          <div class="brand">Up to Date - Current Affairs</div>
        </div>"""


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


def _styles(variant: str, is_hi: bool = False) -> str:
    main_lh = "1.40" if is_hi else "1.32"
    title_lh = "1.32" if is_hi else "1.22"
    if variant == "qa":
        # Question, Answer, and Additional Facts ALL share var(--main-fs) so font size
        # never decreases down the card.
        h1_font = "var(--main-fs)"
        h1_lh = main_lh
        ans_font = "var(--main-fs)"
        fact_font = "var(--main-fs)"
        default_fs = "52px"
    else:
        h1_font = "calc(var(--main-fs) * 1.12)"
        h1_lh = title_lh
        ans_font = "var(--main-fs)"
        fact_font = "var(--main-fs)"
        default_fs = "42px"

    return f"""
  :root {{
    --main-fs: {default_fs};
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    background: #f4f6f9;
    font-family: "Noto Sans", "Noto Sans Devanagari", Arial, sans-serif;
    color: #111827;
    width: {CANVAS_WIDTH}px;
    height: {CANVAS_HEIGHT}px;
    overflow: hidden;
  }}
  .wrap {{
    padding: {WRAP_PAD_TOP}px {WRAP_PAD_SIDE}px {WRAP_PAD_BOTTOM}px {WRAP_PAD_SIDE}px;
    width: {CANVAS_WIDTH}px;
    height: {CANVAS_HEIGHT}px;
    display: flex;
    overflow: hidden;
  }}
  .card {{
    background: #ffffff;
    border: 2px solid #dbe2ea;
    border-radius: 26px;
    padding: {CARD_PAD_TOP}px {CARD_PAD_SIDE}px {CARD_PAD_BOTTOM}px {CARD_PAD_SIDE}px;
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }}
  .content {{
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 0.42em;
    font-size: var(--main-fs);
  }}
  .top-bar {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 18px;
    padding-bottom: 18px;
    margin-bottom: 2px;
    border-bottom: 2px solid #e5e7eb;
    flex-shrink: 0;
  }}
  .badges {{
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    min-width: 0;
  }}
  .badge {{
    background: #eef2ff;
    color: #1e3a8a;
    font-weight: 700;
    font-size: 26px;
    line-height: 1.2;
    padding: 9px 18px;
    border-radius: 999px;
    white-space: nowrap;
  }}
  .brand {{
    font-size: 25px;
    font-weight: 700;
    color: #475569;
    padding-top: 8px;
    white-space: nowrap;
    flex-shrink: 0;
    letter-spacing: 0.01em;
  }}
  h1 {{
    margin: 0;
    font-size: {h1_font};
    line-height: {h1_lh};
    font-weight: 800;
    color: #0f172a;
    overflow-wrap: anywhere;
    word-break: break-word;
  }}
  h2 {{
    margin: 0;
    font-size: 28px;
    line-height: 1.2;
    font-weight: 800;
    color: #1e3a8a;
    letter-spacing: 0.03em;
  }}
  p, .bullet {{
    margin: 0 0 0.28em 0;
    font-size: var(--main-fs);
    line-height: {main_lh};
    overflow-wrap: anywhere;
    word-break: break-word;
  }}
  p:last-child, .bullet:last-child {{
    margin-bottom: 0;
  }}
  .box {{
    border-left: 11px solid #2563eb;
    background: #f8fafc;
    padding: 0.44em 0.56em;
    border-radius: 18px;
    display: flex;
    flex-direction: column;
  }}
  .box.ans {{
    border-left-color: #16a34a;
    background: #f0fdf4;
  }}
  .box.facts {{
    border-left-color: #d97706;
    background: #fffbeb;
  }}
  .box-title {{
    font-size: clamp(24px, calc(var(--main-fs) * 0.54), 34px);
    line-height: 1.2;
    font-weight: 800;
    letter-spacing: 0.04em;
    color: #1d4ed8;
    margin-bottom: 0.34em;
  }}
  .box.ans .box-title {{
    color: #15803d;
  }}
  .box.facts .box-title {{
    color: #b45309;
  }}
  .card .box.ans p,
  .card .box.ans .bullet {{
    font-size: {ans_font};
    line-height: {main_lh};
    font-weight: 700;
    color: #052e16;
  }}
  .card .box.facts p,
  .card .box.facts .bullet {{
    font-size: {fact_font};
    line-height: {main_lh};
    font-weight: 500;
    color: #111827;
    margin-bottom: 0.36em;
  }}
  .card .box.facts p:last-child,
  .card .box.facts .bullet:last-child {{
    margin-bottom: 0;
  }}
  .divider {{
    height: 2px;
    background: #e2e8f0;
    margin: 0.08em 0;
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
<style>{_styles("detailed", is_hi=is_hi)}</style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <div class="content">
        {_header_html(post, lang_badge)}
        <h1>{html.escape(title)}</h1>
        <div class="box">
          <div class="box-title">{html.escape(section_label)}</div>
          {_format_paragraphs_html(body)}
        </div>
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
<style>{_styles("qa", is_hi=is_hi)}</style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <div class="content">
        {_header_html(post, lang_badge)}
        <h1>{html.escape(question)}</h1>
        <div class="box ans">
          <div class="box-title">{html.escape(ans_label)}</div>
          <p>{html.escape(answer)}</p>
        </div>
        {facts_html}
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
<style>{_styles("qa", is_hi=True)}</style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <div class="content">
        {_header_html(post, "EN / HI")}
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
    </div>
  </div>
</body>
</html>"""


_AUTOFIT_JS = """
async ({minFs, maxFs}) => {
  await document.fonts.ready;
  const card = document.querySelector('.card');
  const content = document.querySelector('.content');
  const cs = getComputedStyle(card);
  const padTop = parseFloat(cs.paddingTop) || 0;
  const padBottom = parseFloat(cs.paddingBottom) || 0;
  const padLeft = parseFloat(cs.paddingLeft) || 0;
  const padRight = parseFloat(cs.paddingRight) || 0;
  const maxH = card.clientHeight - padTop - padBottom;
  const maxW = card.clientWidth - padLeft - padRight;

  const fits = (fs) => {
    document.documentElement.style.setProperty('--main-fs', fs + 'px');
    // Force layout reflow
    const h = Math.ceil(content.getBoundingClientRect().height);
    const w = Math.ceil(content.scrollWidth);
    return h <= maxH && w <= maxW + 1;
  };

  let lo = minFs;
  let hi = maxFs;
  let best = minFs;
  while (lo <= hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (fits(mid)) {
      best = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  const ok = fits(best);
  const finalH = Math.ceil(content.getBoundingClientRect().height);
  return {fs: best, ok, finalH, maxH, maxW, scrollW: content.scrollWidth};
}
"""


def _render_html_to_image(
    html_content: str,
    out_dir: Path,
    safe_id: str,
    width: int,
    height: int,
    min_fs: int,
    max_fs: int,
    log_label: str,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    png_path = out_dir / f"{safe_id}.png"

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(
            viewport={"width": width, "height": height},
            device_scale_factor=1,
        )
        page.set_content(html_content, wait_until="networkidle")
        fit = page.evaluate(_AUTOFIT_JS, {"minFs": min_fs, "maxFs": max_fs})
        print(
            f"Auto-fit {log_label}: fs={fit['fs']}px fits={fit['ok']} "
            f"h={fit['finalH']}/{fit['maxH']} w={fit['scrollW']}/{fit['maxW']}"
        )
        page.screenshot(path=str(png_path))
        final_path = png_path
        if png_path.stat().st_size > MAX_PNG_BYTES:
            jpg_path = out_dir / f"{safe_id}.jpg"
            page.screenshot(path=str(jpg_path), type="jpeg", quality=92)
            png_path.unlink(missing_ok=True)
            final_path = jpg_path
        browser.close()

    return [final_path]


def render_post_tiles(post: dict, out_dir: Path) -> list[Path]:
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in post["id"])

    kind = post.get("kind")
    if kind == "detailed_single":
        html_content = _build_detailed_single_html(post)
        min_fs, max_fs = 18, 64
    elif kind == "qa_single":
        html_content = _build_qa_single_html(post)
        min_fs, max_fs = 24, 88
    else:
        html_content = _build_qa_bilingual_html(post)
        min_fs, max_fs = 20, 62

    return _render_html_to_image(
        html_content,
        out_dir,
        safe_id,
        CANVAS_WIDTH,
        CANVAS_HEIGHT,
        min_fs,
        max_fs,
        str(post.get("id")),
    )


# 9:16 portrait at Facebook's 2048px maximum long edge for Stories (1152/2048 = 9/16 exact).
STORY_WIDTH = 1152
STORY_HEIGHT = 2048
# Clear Story UI safe zones: top ~13.7% (header/progress bar), bottom ~19.5% (reply/reactions),
# sides ~6.25% (icons/edge bevels).
STORY_PAD_TOP = 280
STORY_PAD_SIDE = 72
STORY_PAD_BOTTOM = 400


def _story_styles(variant: str, is_hi: bool = False) -> str:
    main_lh = "1.40" if is_hi else "1.32"
    title_lh = "1.32" if is_hi else "1.22"
    if variant == "qa":
        h1_font = "var(--main-fs)"
        h1_lh = main_lh
        default_fs = "46px"
    else:
        h1_font = "calc(var(--main-fs) * 1.12)"
        h1_lh = title_lh
        default_fs = "34px"

    return f"""
  :root {{
    --main-fs: {default_fs};
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    background: linear-gradient(165deg, #0f172a 0%, #1e3a8a 52%, #0f172a 100%);
    font-family: "Noto Sans", "Noto Sans Devanagari", Arial, sans-serif;
    color: #111827;
    width: {STORY_WIDTH}px;
    height: {STORY_HEIGHT}px;
    overflow: hidden;
  }}
  .wrap {{
    padding: {STORY_PAD_TOP}px {STORY_PAD_SIDE}px {STORY_PAD_BOTTOM}px {STORY_PAD_SIDE}px;
    width: {STORY_WIDTH}px;
    height: {STORY_HEIGHT}px;
    display: flex;
    overflow: hidden;
  }}
  .card {{
    background: #ffffff;
    border-radius: 30px;
    padding: 34px 36px;
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.35);
  }}
  .content {{
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 0.42em;
    font-size: var(--main-fs);
  }}
  .top-bar {{
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding-bottom: 16px;
    margin-bottom: 2px;
    border-bottom: 2px solid #e5e7eb;
    flex-shrink: 0;
  }}
  .brand-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }}
  .brand {{
    font-size: 22px;
    font-weight: 800;
    color: #1e3a8a;
    letter-spacing: 0.01em;
    white-space: nowrap;
  }}
  .story-tag {{
    font-size: 20px;
    font-weight: 800;
    letter-spacing: 0.06em;
    color: #ffffff;
    background: #2563eb;
    padding: 5px 14px;
    border-radius: 999px;
    white-space: nowrap;
  }}
  .badges {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }}
  .badge {{
    background: #eef2ff;
    color: #1e3a8a;
    font-weight: 700;
    font-size: 21px;
    line-height: 1.2;
    padding: 7px 14px;
    border-radius: 999px;
    white-space: nowrap;
  }}
  h1 {{
    margin: 0;
    font-size: {h1_font};
    line-height: {h1_lh};
    font-weight: 800;
    color: #0f172a;
    overflow-wrap: anywhere;
    word-break: break-word;
  }}
  p, .bullet {{
    margin: 0 0 0.28em 0;
    font-size: var(--main-fs);
    line-height: {main_lh};
    overflow-wrap: anywhere;
    word-break: break-word;
  }}
  p:last-child, .bullet:last-child {{
    margin-bottom: 0;
  }}
  .box {{
    border-left: 10px solid #2563eb;
    background: #f8fafc;
    padding: 0.44em 0.54em;
    border-radius: 18px;
    display: flex;
    flex-direction: column;
  }}
  .box.ans {{
    border-left-color: #16a34a;
    background: #f0fdf4;
  }}
  .box.facts {{
    border-left-color: #d97706;
    background: #fffbeb;
  }}
  .box-title {{
    font-size: clamp(20px, calc(var(--main-fs) * 0.54), 30px);
    line-height: 1.2;
    font-weight: 800;
    letter-spacing: 0.04em;
    color: #1d4ed8;
    margin-bottom: 0.34em;
  }}
  .box.ans .box-title {{
    color: #15803d;
  }}
  .box.facts .box-title {{
    color: #b45309;
  }}
  .card .box.ans p,
  .card .box.ans .bullet {{
    font-size: var(--main-fs);
    line-height: {main_lh};
    font-weight: 700;
    color: #052e16;
  }}
  .card .box.facts p,
  .card .box.facts .bullet {{
    font-size: var(--main-fs);
    line-height: {main_lh};
    font-weight: 500;
    color: #111827;
    margin-bottom: 0.34em;
  }}
  .card .box.facts p:last-child,
  .card .box.facts .bullet:last-child {{
    margin-bottom: 0;
  }}
"""


def _story_header_html(post: dict, lang_badge: str) -> str:
    is_hi = post.get("lang") == "hi"
    story_tag = "डेली स्टोरी" if is_hi else "DAILY STORY"
    return f"""
        <div class="top-bar">
          <div class="brand-row">
            <div class="brand">Up to Date - Current Affairs</div>
            <div class="story-tag">{html.escape(story_tag)}</div>
          </div>
          <div class="badges">{_badges_html(post, lang_badge)}</div>
        </div>"""


def _build_story_html(post: dict) -> tuple[str, int, int]:
    is_hi = post.get("lang") == "hi"
    lang_badge = "HI / हिन्दी" if is_hi else "EN / English"
    kind = post.get("kind")

    if kind == "qa_single":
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
        body_html = f"""
        <h1>{html.escape(question)}</h1>
        <div class="box ans">
          <div class="box-title">{html.escape(ans_label)}</div>
          <p>{html.escape(answer)}</p>
        </div>
        {facts_html}"""
        style = _story_styles("qa", is_hi=is_hi)
        min_fs, max_fs = 22, 72
    else:
        title = (post.get("title_hi") if is_hi else post.get("title_en")) or ""
        body = (post.get("details_hi") if is_hi else post.get("details_en")) or ""
        section_label = "परीक्षा नोट्स • मुख्य तथ्य" if is_hi else "EXAM NOTES • GS FACTS"
        body_html = f"""
        <h1>{html.escape(title)}</h1>
        <div class="box">
          <div class="box-title">{html.escape(section_label)}</div>
          {_format_paragraphs_html(body)}
        </div>"""
        style = _story_styles("detailed", is_hi=is_hi)
        min_fs, max_fs = 18, 52

    doc = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>{style}</style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <div class="content">
        {_story_header_html(post, lang_badge)}
        {body_html}
      </div>
    </div>
  </div>
</body>
</html>"""
    return doc, min_fs, max_fs


def render_story_tile(post: dict, out_dir: Path) -> list[Path]:
    safe_id = "story_" + "".join(c if c.isalnum() or c in "-_" else "_" for c in post["id"])
    html_content, min_fs, max_fs = _build_story_html(post)
    return _render_html_to_image(
        html_content,
        out_dir,
        safe_id,
        STORY_WIDTH,
        STORY_HEIGHT,
        min_fs,
        max_fs,
        f"story:{post.get('id')}",
    )
