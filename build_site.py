#!/usr/bin/env python3
"""Build a clean, self-contained Thai web portal from drafts/*.md into site/index.html.

Designed for the "คลังความรู้ทาง DIGITAL" workflow so staff can browse,
search, filter by date, and copy articles or infographic cover text with one click.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from generate_banners import find_browser_binary, render_banner_png

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
DRAFTS_DIR = BASE_DIR / "drafts"
SITE_DIR = BASE_DIR / "site"
BANNERS_DIR = SITE_DIR / "banners"
BANGKOK_TZ = timezone(timedelta(hours=7))


@dataclass
class Article:
    article_id: str
    draft_file: str
    date_str: str
    generated_meta: str
    title: str
    excerpt: str = ""
    cover_text: str = ""
    keywords: list[str] = field(default_factory=list)
    body_markdown: str = ""
    source_title: str = ""
    source_name: str = ""
    source_url: str = ""
    raw_markdown: str = ""
    banner_rel_path: str = ""


def format_inline_markdown(text: str) -> str:
    """Safely escape HTML and convert inline bold/code/links to HTML."""
    escaped = html.escape(text.strip(), quote=True)
    # Inline code
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    # Bold
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    # Italic (single asterisk not inside words)
    escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", escaped)
    return escaped


def render_body_html(md: str) -> str:
    """Convert article body markdown (h4, paragraphs, ul, ol) to safe semantic HTML."""
    lines = md.splitlines()
    out: list[str] = []
    in_ul = False
    in_ol = False
    para_buf: list[str] = []

    def flush_para() -> None:
        nonlocal para_buf
        if para_buf:
            joined = " ".join(para_buf).strip()
            if joined:
                out.append(f"<p>{format_inline_markdown(joined)}</p>")
            para_buf = []

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            flush_para()
            close_lists()
            continue

        h_match = re.match(r"^(#{3,5})\s+(.+)$", line)
        if h_match:
            flush_para()
            close_lists()
            out.append(f"<h4>{format_inline_markdown(h_match.group(2))}</h4>")
            continue

        ul_match = re.match(r"^[-*•]\s+(.+)$", line)
        if ul_match:
            flush_para()
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{format_inline_markdown(ul_match.group(1))}</li>")
            continue

        ol_match = re.match(r"^\d+\.\s+(.+)$", line)
        if ol_match:
            flush_para()
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{format_inline_markdown(ol_match.group(1))}</li>")
            continue

        close_lists()
        para_buf.append(line)

    flush_para()
    close_lists()
    return "\n".join(out)


def parse_keywords(raw: str) -> list[str]:
    """Extract clean keyword pills from comma-separated or backtick-wrapped text."""
    cleaned = raw.strip()
    if not cleaned:
        return []
    parts = [p.strip().strip("`\"' ") for p in cleaned.split(",")]
    return [p for p in parts if p]


def parse_article_block(
    block: str,
    draft_file: str,
    date_str: str,
    generated_meta: str,
    index: int,
) -> Article | None:
    """Parse one Markdown article block into a structured Article."""
    block = block.strip()
    if not block or not block.startswith("## "):
        return None

    lines = block.splitlines()
    heading = lines[0][3:].strip()
    rest = "\n".join(lines[1:]).strip()

    # Handle case where model used literal "## หัวข้อบทความ (Title)" followed by title line
    if heading.startswith("หัวข้อบทความ") and rest:
        rest_lines = [l for l in rest.splitlines()]
        for i, l in enumerate(rest_lines):
            if l.strip() and not l.strip().startswith("###"):
                heading = l.strip().lstrip("#").strip()
                rest = "\n".join(rest_lines[i + 1 :]).strip()
                break

    # Split by level-3 headings (### ...)
    sections: dict[str, str] = {}
    current_key = ""
    buf: list[str] = []
    for line in rest.splitlines():
        if line.startswith("### "):
            if current_key:
                sections[current_key] = "\n".join(buf).strip()
            current_key = line[4:].strip()
            buf = []
        else:
            buf.append(line)
    if current_key:
        sections[current_key] = "\n".join(buf).strip()

    excerpt = ""
    cover_text = ""
    keywords: list[str] = []
    body_md = ""
    source_title = ""
    source_name = ""
    source_url = ""

    for sec_title, sec_body in sections.items():
        low = sec_title.lower()
        if "คำอธิบายย่อ" in sec_title or "excerpt" in low:
            excerpt = re.sub(r"\s+", " ", sec_body).strip()
        elif "ภาพหน้าปก" in sec_title or "infographic" in low or "banner" in low:
            for line in sec_body.splitlines():
                s = line.strip().lstrip("-*").strip()
                if "ข้อความสั้น" in s:
                    m = re.split(r":\s*\*{0,2}\s*", s, maxsplit=1)
                    if len(m) == 2:
                        cover_text = m[1].strip().strip('"“”')
                elif "คีย์เวิร์ด" in s or "keyword" in s.lower():
                    m = re.split(r":\s*\*{0,2}\s*", s, maxsplit=1)
                    if len(m) == 2:
                        keywords = parse_keywords(m[1])
        elif "เนื้อหา" in sec_title:
            body_md = sec_body.strip()
        elif "แหล่งที่มา" in sec_title or "source" in low:
            link_match = re.search(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", sec_body)
            if link_match:
                label = link_match.group(1).strip()
                source_url = link_match.group(2).strip()
                if " — " in label:
                    source_title, source_name = [p.strip() for p in label.rsplit(" — ", 1)]
                else:
                    source_title = label
                    source_name = "แหล่งข่าวต้นฉบับ"

    slug_base = re.sub(r"[^a-zA-Z0-9]+", "-", draft_file.replace(".md", "")).strip("-")
    return Article(
        article_id=f"{slug_base}-{index}",
        draft_file=draft_file,
        date_str=date_str,
        generated_meta=generated_meta,
        title=heading,
        excerpt=excerpt,
        cover_text=cover_text,
        keywords=keywords,
        body_markdown=body_md or rest,
        source_title=source_title,
        source_name=source_name,
        source_url=source_url,
        raw_markdown=block,
    )


def load_all_articles() -> list[Article]:
    """Load and parse all Markdown drafts in drafts/ ordered newest first."""
    if not DRAFTS_DIR.exists():
        return []

    md_files = sorted(DRAFTS_DIR.glob("*.md"), key=lambda p: p.name, reverse=True)
    articles: list[Article] = []

    for md_path in md_files:
        text = md_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        date_match = re.search(r"(\d{4}-\d{2}-\d{2})", md_path.name)
        date_str = date_match.group(1) if date_match else md_path.stem

        meta_match = re.search(r"^>\s*(.+)$", text, flags=re.MULTILINE)
        generated_meta = meta_match.group(1).strip() if meta_match else f"ประจำวันที่ {date_str}"

        # Split blocks on horizontal rules
        parts = re.split(r"\n---+\n", text)
        idx = 1
        for part in parts:
            trimmed = part.strip()
            if trimmed.startswith("## "):
                parsed = parse_article_block(trimmed, md_path.name, date_str, generated_meta, idx)
                if parsed:
                    articles.append(parsed)
                    idx += 1

    return articles


def format_thai_date(date_str: str) -> str:
    """Format YYYY-MM-DD into readable Thai Buddhist Era date."""
    months = (
        "",
        "ม.ค.",
        "ก.พ.",
        "มี.ค.",
        "เม.ย.",
        "พ.ค.",
        "มิ.ย.",
        "ก.ค.",
        "ส.ค.",
        "ก.ย.",
        "ต.ค.",
        "พ.ย.",
        "ธ.ค.",
    )
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return f"{dt.day} {months[dt.month]} {dt.year + 543}"
    except ValueError:
        return date_str


def build_wordpress_html(article: Article) -> str:
    """Build clean semantic HTML ready to paste directly into WordPress Gutenberg."""
    parts: list[str] = []
    if article.excerpt:
        parts.append(f"<p>{html.escape(article.excerpt)}</p>")
    body_html = render_body_html(article.body_markdown)
    # Promote <h4> to <h2> so WordPress Gutenberg uses H2 section headings like sub.led.go.th/it/
    body_html = body_html.replace("<h4>", "<h2>").replace("</h4>", "</h2>")
    parts.append(body_html)
    if article.source_url and article.source_url.startswith(("http://", "https://")):
        safe_url = html.escape(article.source_url, quote=True)
        safe_label = html.escape(article.source_url)
        parts.append(
            f'<p>ที่มา: <a href="{safe_url}" target="_blank" rel="noopener noreferrer">{safe_label}</a></p>'
        )
    return "\n".join(parts)


def build_plain_copy_text(article: Article) -> str:
    """Build clean plain-text copy matching sub.led.go.th/it/ house style."""
    lines: list[str] = []
    if article.excerpt:
        lines.extend([article.excerpt, ""])

    body_clean = re.sub(r"^#{3,5}\s+", "", article.body_markdown, flags=re.MULTILINE)
    body_clean = re.sub(r"\*\*([^*]+)\*\*", r"\1", body_clean)
    body_clean = re.sub(r"`([^`]+)`", r"\1", body_clean)
    lines.append(body_clean.strip())

    if article.source_url:
        lines.extend(["", f"ที่มา: {article.source_url}"])
    return "\n".join(lines).strip()


def render_article_card(article: Article, is_open: bool) -> str:
    """Render one semantic <article class='card'> element."""
    thai_date = format_thai_date(article.date_str)
    safe_title = html.escape(article.title)
    safe_excerpt = html.escape(article.excerpt)
    safe_source_name = html.escape(article.source_name or "ข่าวดิจิทัล")
    safe_source_title = html.escape(article.source_title or article.source_url)
    safe_url = html.escape(article.source_url, quote=True) if article.source_url.startswith(("http://", "https://")) else ""
    safe_cover = html.escape(article.cover_text)
    keywords_joined = ", ".join(article.keywords)
    safe_keywords_joined = html.escape(keywords_joined, quote=True)
    body_html = render_body_html(article.body_markdown)

    search_blob = html.escape(
        f"{article.title} {article.excerpt} {article.cover_text} {keywords_joined} {article.source_name} {article.date_str}".lower(),
        quote=True,
    )

    keyword_chips = "".join(
        f'<span class="kw-chip">{html.escape(kw)}</span>' for kw in article.keywords
    )

    banner_preview = ""
    download_banner_btn = ""
    if article.banner_rel_path:
        safe_banner = html.escape(article.banner_rel_path, quote=True)
        dl_name = html.escape(f"banner-{article.article_id}.png", quote=True)
        loading_attr = "eager" if is_open else "lazy"
        banner_preview = f"""
        <figure class="banner-preview">
          <img src="{safe_banner}" alt="ภาพหน้าปก: {safe_title}" width="1200" height="630" loading="{loading_attr}">
        </figure>"""
        download_banner_btn = (
            f'<a class="btn-chip btn-chip--download" href="{safe_banner}" download="{dl_name}">'
            f'ดาวน์โหลดรูปปก (.png)</a>'
        )

    cover_block = ""
    if article.cover_text or article.keywords or article.banner_rel_path:
        cover_block = f"""
        <section class="banner-box" aria-label="ข้อมูลสำหรับจัดทำภาพหน้าปก">
          <div class="banner-box__head">
            <span class="banner-box__label">ภาพหน้าปกและข้อมูลจัดทำ Infographic / Banner</span>
            <div class="banner-box__actions">
              {download_banner_btn}
              {f'<button type="button" class="btn-chip" data-copy-text="{html.escape(article.cover_text, quote=True)}">คัดลอกข้อความหน้าปก</button>' if article.cover_text else ''}
              {f'<button type="button" class="btn-chip" data-copy-text="{safe_keywords_joined}">คัดลอกคีย์เวิร์ด</button>' if article.keywords else ''}
            </div>
          </div>
          {banner_preview}
          {f'<p class="banner-box__quote">“{safe_cover}”</p>' if article.cover_text else ''}
          {f'<div class="kw-list" aria-label="คีย์เวิร์ดค้นหารูปประกอบ">{keyword_chips}</div>' if article.keywords else ''}
        </section>"""

    open_attr = " open" if is_open else ""
    source_btn = (
        f'<a class="btn-link" href="{safe_url}" target="_blank" rel="noopener noreferrer">'
        f'อ่านข่าวต้นฉบับ ({safe_source_name}) <span aria-hidden="true">↗</span></a>'
        if safe_url
        else ""
    )

    return f"""
      <article class="card" id="{html.escape(article.article_id)}" data-date="{html.escape(article.date_str)}" data-search="{search_blob}">
        <header class="card__header">
          <div class="meta-row">
            <time class="badge badge--date" datetime="{html.escape(article.date_str)}">{thai_date}</time>
            <span class="badge badge--source">{safe_source_name}</span>
            <span class="badge badge--file">{html.escape(article.draft_file)}</span>
          </div>
          <h2 class="card__title">{safe_title}</h2>
        </header>

        <div class="card__content">
          {f'<p class="excerpt">{safe_excerpt}</p>' if article.excerpt else ''}
          {cover_block}
          <details class="article-body"{open_attr}>
            <summary class="article-body__toggle">
              <span class="toggle-open">ซ่อนเนื้อหาบทความเต็ม</span>
              <span class="toggle-closed">อ่านเนื้อหาบทความเต็มรูปแบบ</span>
            </summary>
            <div class="prose">
              {body_html}
            </div>
          </details>
        </div>

        <footer class="card__footer">
          <div class="footer-actions">
            <button type="button" class="btn-primary" data-copy-article="{html.escape(article.article_id)}" data-copy-mode="wordpress">คัดลอกเนื้อหาวาง WordPress</button>
            <button type="button" class="btn-secondary" data-copy-text="{safe_title}">คัดลอกหัวข้อ</button>
            <button type="button" class="btn-secondary" data-copy-article="{html.escape(article.article_id)}" data-copy-mode="markdown">Markdown</button>
          </div>
          {source_btn}
        </footer>
      </article>"""


def build_html(articles: list[Article]) -> str:
    """Generate the complete self-contained index.html page."""
    now_bkk = datetime.now(tz=BANGKOK_TZ)
    updated_str = f"{format_thai_date(now_bkk.strftime('%Y-%m-%d'))} เวลา {now_bkk.strftime('%H:%M')} น."

    unique_dates: list[str] = []
    for a in articles:
        if a.date_str not in unique_dates:
            unique_dates.append(a.date_str)

    date_buttons = ['<button type="button" class="filter-pill is-active" data-filter-date="all">ทั้งหมด (' + str(len(articles)) + ')</button>']
    for d in unique_dates:
        count = sum(1 for a in articles if a.date_str == d)
        date_buttons.append(
            f'<button type="button" class="filter-pill" data-filter-date="{html.escape(d)}">'
            f'{format_thai_date(d)} ({count})</button>'
        )

    toc_items = "".join(
        f'<li><a class="toc-link" href="#{html.escape(a.article_id)}" data-date="{html.escape(a.date_str)}">'
        f'<span class="toc-date">{format_thai_date(a.date_str)}</span>'
        f'<span class="toc-title">{html.escape(a.title)}</span></a></li>'
        for a in articles
    )

    cards_html = (
        "\n".join(render_article_card(a, is_open=(i < 2)) for i, a in enumerate(articles))
        if articles
        else '<div class="empty-state"><p>ยังไม่มีบทความฉบับร่างในโฟลเดอร์ <code>drafts/</code></p></div>'
    )

    copy_payload = {
        a.article_id: {
            "wordpress_html": build_wordpress_html(a),
            "plain": build_plain_copy_text(a),
            "markdown": a.raw_markdown,
        }
        for a in articles
    }
    copy_json = json.dumps(copy_payload, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <title>คลังความรู้ทาง DIGITAL — ข่าวและบทความฉบับร่าง</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Thai:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    :root {{
      --bg-light: #f4f6fa;
      --bg-dark: #0f141e;
      --surface-light: #ffffff;
      --surface-dark: #161d2b;
      --surface-alt-light: #f0f4ff;
      --surface-alt-dark: #1d273b;
      --text-light: #162033;
      --text-dark: #e8eef8;
      --muted-light: #52607a;
      --muted-dark: #9aa9c4;
      --border-light: #dce3f0;
      --border-dark: #28354d;
      --brand-light: #1d4ed8;
      --brand-dark: #60a5fa;
      --brand-contrast-light: #ffffff;
      --brand-contrast-dark: #0b1220;
      --accent-soft-light: #e0ebff;
      --accent-soft-dark: #1e3154;

      --bg: var(--bg-light);
      --surface: var(--surface-light);
      --surface-alt: var(--surface-alt-light);
      --text: var(--text-light);
      --muted: var(--muted-light);
      --border: var(--border-light);
      --brand: var(--brand-light);
      --brand-contrast: var(--brand-contrast-light);
      --accent-soft: var(--accent-soft-light);

      color-scheme: light dark;
      accent-color: var(--brand);
      scroll-behavior: smooth;
    }}

    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: var(--bg-dark);
        --surface: var(--surface-dark);
        --surface-alt: var(--surface-alt-dark);
        --text: var(--text-dark);
        --muted: var(--muted-dark);
        --border: var(--border-dark);
        --brand: var(--brand-dark);
        --brand-contrast: var(--brand-contrast-dark);
        --accent-soft: var(--accent-soft-dark);
      }}
    }}

    @supports (color: light-dark(white, black)) {{
      :root {{
        --bg: light-dark(var(--bg-light), var(--bg-dark));
        --surface: light-dark(var(--surface-light), var(--surface-dark));
        --surface-alt: light-dark(var(--surface-alt-light), var(--surface-alt-dark));
        --text: light-dark(var(--text-light), var(--text-dark));
        --muted: light-dark(var(--muted-light), var(--muted-dark));
        --border: light-dark(var(--border-light), var(--border-dark));
        --brand: light-dark(var(--brand-light), var(--brand-dark));
        --brand-contrast: light-dark(var(--brand-contrast-light), var(--brand-contrast-dark));
        --accent-soft: light-dark(var(--accent-soft-light), var(--accent-soft-dark));
      }}
    }}

    :root[data-theme="light"] {{
      color-scheme: light;
      --bg: var(--bg-light);
      --surface: var(--surface-light);
      --surface-alt: var(--surface-alt-light);
      --text: var(--text-light);
      --muted: var(--muted-light);
      --border: var(--border-light);
      --brand: var(--brand-light);
      --brand-contrast: var(--brand-contrast-light);
      --accent-soft: var(--accent-soft-light);
    }}

    :root[data-theme="dark"] {{
      color-scheme: dark;
      --bg: var(--bg-dark);
      --surface: var(--surface-dark);
      --surface-alt: var(--surface-alt-dark);
      --text: var(--text-dark);
      --muted: var(--muted-dark);
      --border: var(--border-dark);
      --brand: var(--brand-dark);
      --brand-contrast: var(--brand-contrast-dark);
      --accent-soft: var(--accent-soft-dark);
    }}

    *, *::before, *::after {{
      box-sizing: border-box;
    }}

    body {{
      margin: 0;
      min-height: 100dvh;
      background: var(--bg);
      color: var(--text);
      font-family: "Noto Sans Thai", system-ui, -apple-system, "Segoe UI", sans-serif;
      line-height: 1.72;
      -webkit-font-smoothing: antialiased;
    }}

    .topbar {{
      position: sticky;
      top: 0;
      z-index: 20;
      background: color-mix(in srgb, var(--surface) 88%, transparent);
      backdrop-filter: blur(12px);
      border-bottom: 1px solid var(--border);
    }}

    .topbar__inner {{
      max-width: 1240px;
      margin: 0 auto;
      padding: 0.9rem 1.25rem;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.85rem;
    }}

    .brand {{
      display: flex;
      align-items: center;
      gap: 0.75rem;
    }}

    .brand__icon {{
      width: 2.4rem;
      height: 2.4rem;
      border-radius: 0.65rem;
      background: var(--brand);
      color: var(--brand-contrast);
      display: grid;
      place-items: center;
      font-weight: 700;
      font-size: 1rem;
      flex-shrink: 0;
    }}

    .brand__title {{
      margin: 0;
      font-size: clamp(1.1rem, 0.95rem + 0.6vw, 1.35rem);
      line-height: 1.25;
      font-weight: 700;
    }}

    .brand__sub {{
      margin: 0.1rem 0 0;
      font-size: 0.82rem;
      color: var(--muted);
    }}

    .topbar__controls {{
      display: flex;
      align-items: center;
      gap: 0.6rem;
      flex: 1 1 280px;
      justify-content: flex-end;
    }}

    .search-input {{
      width: min(100%, 340px);
      padding: 0.55rem 0.9rem;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
      font: inherit;
      font-size: 0.92rem;
    }}

    .search-input:focus-visible {{
      outline: 2px solid var(--brand);
      outline-offset: 2px;
    }}

    .theme-btn {{
      padding: 0.5rem 0.85rem;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font: inherit;
      font-size: 0.85rem;
      cursor: pointer;
      white-space: nowrap;
    }}

    .theme-btn:hover {{
      border-color: var(--brand);
    }}

    .layout {{
      max-width: 1240px;
      margin: 0 auto;
      padding: 1.5rem 1.25rem 3.5rem;
      display: grid;
      grid-template-columns: 290px minmax(0, 1fr);
      gap: 1.75rem;
      align-items: start;
    }}

    @media (max-width: 960px) {{
      .layout {{
        grid-template-columns: 1fr;
      }}
      .sidebar {{
        position: static !important;
      }}
    }}

    .sidebar {{
      position: sticky;
      top: 5.5rem;
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }}

    .panel {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 1rem;
      padding: 1rem;
    }}

    .panel__title {{
      margin: 0 0 0.7rem;
      font-size: 0.88rem;
      font-weight: 700;
      color: var(--muted);
      letter-spacing: 0.01em;
    }}

    .filter-pills {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.45rem;
    }}

    .filter-pill {{
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
      border-radius: 999px;
      padding: 0.35rem 0.75rem;
      font: inherit;
      font-size: 0.82rem;
      cursor: pointer;
      transition: border-color 0.15s ease, background-color 0.15s ease;
    }}

    .filter-pill:hover {{
      border-color: var(--brand);
    }}

    .filter-pill.is-active {{
      background: var(--brand);
      color: var(--brand-contrast);
      border-color: var(--brand);
      font-weight: 600;
    }}

    .toc-list {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 0.45rem;
      max-height: 55dvh;
      overflow-y: auto;
    }}

    .toc-link {{
      display: flex;
      flex-direction: column;
      gap: 0.15rem;
      padding: 0.55rem 0.7rem;
      border-radius: 0.65rem;
      text-decoration: none;
      color: var(--text);
      border: 1px solid transparent;
    }}

    .toc-link:hover {{
      background: var(--surface-alt);
      border-color: var(--border);
    }}

    .toc-date {{
      font-size: 0.75rem;
      color: var(--muted);
    }}

    .toc-title {{
      font-size: 0.86rem;
      font-weight: 500;
      line-height: 1.4;
    }}

    .feed {{
      display: flex;
      flex-direction: column;
      gap: 1.4rem;
    }}

    .feed-status {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 0.5rem;
      font-size: 0.88rem;
      color: var(--muted);
      padding: 0 0.2rem;
    }}

    .card {{
      container-type: inline-size;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 1.15rem;
      padding: clamp(1.15rem, 1rem + 0.8vw, 1.75rem);
      display: flex;
      flex-direction: column;
      gap: 1.1rem;
      scroll-margin-top: 5.75rem;
    }}

    .card.is-hidden,
    .toc-link.is-hidden {{
      display: none;
    }}

    .meta-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.45rem;
      margin-bottom: 0.55rem;
    }}

    .badge {{
      display: inline-flex;
      align-items: center;
      padding: 0.2rem 0.65rem;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 600;
    }}

    .badge--date {{
      background: var(--accent-soft);
      color: var(--brand);
    }}

    .badge--source {{
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border);
    }}

    .badge--file {{
      background: transparent;
      color: var(--muted);
      font-weight: 500;
      font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
      font-size: 0.74rem;
    }}

    .card__title {{
      margin: 0;
      font-size: clamp(1.2rem, 1.05rem + 0.7vw, 1.55rem);
      line-height: 1.38;
      font-weight: 700;
    }}

    .excerpt {{
      margin: 0 0 1rem;
      font-size: 1rem;
      color: var(--muted);
      border-left: 3px solid var(--brand);
      padding-left: 0.9rem;
    }}

    .banner-box {{
      background: var(--surface-alt);
      border: 1px solid var(--border);
      border-radius: 0.9rem;
      padding: 1rem 1.1rem;
      margin-bottom: 1.1rem;
      display: flex;
      flex-direction: column;
      gap: 0.65rem;
    }}

    .banner-box__head {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.5rem;
    }}

    .banner-box__label {{
      font-size: 0.8rem;
      font-weight: 700;
      color: var(--brand);
    }}

    .banner-box__actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.4rem;
    }}

    .banner-box__quote {{
      margin: 0;
      font-size: 1.02rem;
      font-weight: 600;
      line-height: 1.5;
    }}

    .banner-preview {{
      margin: 0.25rem 0 0.15rem;
      border-radius: 0.75rem;
      overflow: hidden;
      border: 1px solid var(--border);
      background: #0b1120;
    }}

    .banner-preview img {{
      display: block;
      width: 100%;
      height: auto;
      aspect-ratio: 1200 / 630;
      object-fit: cover;
    }}

    .btn-chip--download {{
      text-decoration: none;
      background: var(--brand);
      color: var(--brand-contrast);
      border-color: var(--brand);
      font-weight: 600;
    }}

    .btn-chip--download:hover {{
      opacity: 0.9;
    }}

    .kw-list {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.4rem;
    }}

    .kw-chip {{
      font-size: 0.78rem;
      padding: 0.18rem 0.6rem;
      border-radius: 0.45rem;
      background: var(--surface);
      border: 1px solid var(--border);
      color: var(--muted);
      font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    }}

    .article-body {{
      border-top: 1px solid var(--border);
      padding-top: 0.95rem;
    }}

    .article-body__toggle {{
      cursor: pointer;
      font-weight: 600;
      font-size: 0.92rem;
      color: var(--brand);
      user-select: none;
      list-style: none;
      display: inline-flex;
      align-items: center;
      gap: 0.4rem;
    }}

    .article-body__toggle::-webkit-details-marker {{
      display: none;
    }}

    .article-body__toggle::before {{
      content: "▸";
      display: inline-block;
      transition: transform 0.15s ease;
    }}

    .article-body[open] .article-body__toggle::before {{
      transform: rotate(90deg);
    }}

    .article-body[open] .toggle-closed,
    .article-body:not([open]) .toggle-open {{
      display: none;
    }}

    .prose {{
      margin-top: 0.9rem;
      font-size: 0.98rem;
    }}

    .prose h4 {{
      margin: 1.2rem 0 0.45rem;
      font-size: 1.05rem;
      font-weight: 700;
      color: var(--text);
    }}

    .prose p {{
      margin: 0 0 0.85rem;
    }}

    .prose ul, .prose ol {{
      margin: 0 0 0.95rem;
      padding-left: 1.35rem;
    }}

    .prose li {{
      margin-bottom: 0.45rem;
    }}

    .prose code {{
      background: var(--bg);
      border: 1px solid var(--border);
      padding: 0.1rem 0.35rem;
      border-radius: 0.35rem;
      font-size: 0.88em;
    }}

    .card__footer {{
      border-top: 1px solid var(--border);
      padding-top: 0.95rem;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.75rem;
    }}

    .footer-actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
    }}

    .btn-primary, .btn-secondary, .btn-chip {{
      font: inherit;
      cursor: pointer;
      border-radius: 0.6rem;
      font-weight: 600;
      transition: opacity 0.15s ease, border-color 0.15s ease;
    }}

    .btn-primary {{
      background: var(--brand);
      color: var(--brand-contrast);
      border: 1px solid var(--brand);
      padding: 0.5rem 0.95rem;
      font-size: 0.88rem;
    }}

    .btn-primary:hover {{
      opacity: 0.9;
    }}

    .btn-secondary {{
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 0.5rem 0.9rem;
      font-size: 0.88rem;
    }}

    .btn-secondary:hover, .btn-chip:hover {{
      border-color: var(--brand);
    }}

    .btn-chip {{
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 0.24rem 0.6rem;
      font-size: 0.76rem;
      font-weight: 500;
    }}

    .btn-link {{
      color: var(--brand);
      font-size: 0.88rem;
      font-weight: 600;
      text-decoration: none;
    }}

    .btn-link:hover {{
      text-decoration: underline;
    }}

    @container (max-width: 520px) {{
      .card__footer {{
        flex-direction: column;
        align-items: stretch;
      }}
      .footer-actions {{
        display: grid;
        grid-template-columns: 1fr;
      }}
    }}

    .empty-state {{
      background: var(--surface);
      border: 1px dashed var(--border);
      border-radius: 1rem;
      padding: 2.5rem 1.25rem;
      text-align: center;
      color: var(--muted);
    }}

    .toast {{
      position: fixed;
      right: 1.25rem;
      bottom: 1.25rem;
      background: var(--text);
      color: var(--surface);
      padding: 0.65rem 1rem;
      border-radius: 0.7rem;
      font-size: 0.88rem;
      font-weight: 600;
      opacity: 0;
      transform: translateY(8px);
      pointer-events: none;
      transition: opacity 0.2s ease, transform 0.2s ease;
      z-index: 50;
    }}

    .toast.is-visible {{
      opacity: 1;
      transform: translateY(0);
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar__inner">
      <div class="brand">
        <div class="brand__icon" aria-hidden="true">DK</div>
        <div>
          <h1 class="brand__title">คลังความรู้ทาง DIGITAL</h1>
          <p class="brand__sub">อัปเดตอัตโนมัติทุกวันพุธและศุกร์ 08:30 น. · อัปเดตล่าสุด {updated_str}</p>
        </div>
      </div>
      <div class="topbar__controls">
        <input id="searchInput" class="search-input" type="search" placeholder="ค้นหาหัวข้อข่าว, คีย์เวิร์ด, แหล่งข่าว..." aria-label="ค้นหาบทความ">
        <button id="themeToggle" type="button" class="theme-btn" aria-label="สลับโหมดสี">ธีม: อัตโนมัติ</button>
      </div>
    </div>
  </header>

  <main class="layout">
    <aside class="sidebar" aria-label="ตัวกรองและสารบัญบทความ">
      <section class="panel">
        <h2 class="panel__title">กรองตามวันที่เผยแพร่</h2>
        <div class="filter-pills" id="dateFilters">
          {''.join(date_buttons)}
        </div>
      </section>

      <section class="panel">
        <h2 class="panel__title">สารบัญบทความ ({len(articles)} เรื่อง)</h2>
        <ul class="toc-list" id="tocList">
          {toc_items}
        </ul>
      </section>
    </aside>

    <section class="feed" aria-label="รายการบทความ">
      <div class="feed-status">
        <span id="resultCount">แสดงทั้งหมด {len(articles)} บทความ</span>
        <span>พร้อมวางลง <strong>sub.led.go.th/it/</strong> (ใส่รูปปกทั้ง Featured Image และบนสุดของเนื้อหา)</span>
      </div>
      <div id="articlesContainer">
        {cards_html}
      </div>
      <div id="noMatchState" class="empty-state" hidden>
        <p>ไม่พบบทความที่ตรงกับคำค้นหา</p>
      </div>
    </section>
  </main>

  <div id="toast" class="toast" role="status" aria-live="polite"></div>

  <script id="copyData" type="application/json">{copy_json}</script>
  <script>
    (() => {{
      const copyMap = JSON.parse(document.getElementById("copyData").textContent || "{{}}");
      const cards = Array.from(document.querySelectorAll(".card"));
      const tocLinks = Array.from(document.querySelectorAll(".toc-link"));
      const searchInput = document.getElementById("searchInput");
      const filterButtons = Array.from(document.querySelectorAll(".filter-pill"));
      const resultCount = document.getElementById("resultCount");
      const noMatchState = document.getElementById("noMatchState");
      const toast = document.getElementById("toast");
      const themeToggle = document.getElementById("themeToggle");

      let activeDate = "all";
      let toastTimer = null;

      function showToast(msg) {{
        toast.textContent = msg;
        toast.classList.add("is-visible");
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => toast.classList.remove("is-visible"), 2200);
      }}

      async function copyText(text, label) {{
        try {{
          await navigator.clipboard.writeText(text);
          showToast(label || "คัดลอกลงคลิปบอร์ดแล้ว");
        }} catch {{
          const ta = document.createElement("textarea");
          ta.value = text;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          document.execCommand("copy");
          ta.remove();
          showToast(label || "คัดลอกลงคลิปบอร์ดแล้ว");
        }}
      }}

      function applyFilters() {{
        const q = (searchInput.value || "").trim().toLowerCase();
        let visible = 0;

        cards.forEach((card, i) => {{
          const matchDate = activeDate === "all" || card.dataset.date === activeDate;
          const matchQuery = !q || (card.dataset.search || "").includes(q);
          const show = matchDate && matchQuery;
          card.classList.toggle("is-hidden", !show);
          if (tocLinks[i]) tocLinks[i].classList.toggle("is-hidden", !show);
          if (show) visible += 1;
        }});

        resultCount.textContent = `แสดง ${{visible}} จาก ${{cards.length}} บทความ`;
        noMatchState.hidden = visible > 0 || cards.length === 0;
      }}

      filterButtons.forEach((btn) => {{
        btn.addEventListener("click", () => {{
          activeDate = btn.dataset.filterDate || "all";
          filterButtons.forEach((b) => b.classList.toggle("is-active", b === btn));
          applyFilters();
        }});
      }});

      searchInput.addEventListener("input", applyFilters);

      async function copyRichHtml(htmlContent, plainFallback, label) {{
        try {{
          if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {{
            const item = new ClipboardItem({{
              "text/html": new Blob([htmlContent], {{ type: "text/html" }}),
              "text/plain": new Blob([plainFallback], {{ type: "text/plain" }}),
            }});
            await navigator.clipboard.write([item]);
            showToast(label || "คัดลอกวาง WordPress แล้ว");
            return;
          }}
        }} catch {{
          // Fall back to plain text below
        }}
        await copyText(plainFallback, label || "คัดลอกข้อความแล้ว");
      }}

      document.addEventListener("click", (e) => {{
        const chipBtn = e.target.closest("[data-copy-text]");
        if (chipBtn) {{
          copyText(chipBtn.dataset.copyText, "คัดลอกเรียบร้อยแล้ว");
          return;
        }}
        const artBtn = e.target.closest("[data-copy-article]");
        if (artBtn) {{
          const id = artBtn.dataset.copyArticle;
          const mode = artBtn.dataset.copyMode || "wordpress";
          const entry = copyMap[id];
          if (!entry) return;
          if (mode === "wordpress" && entry.wordpress_html) {{
            copyRichHtml(
              entry.wordpress_html,
              entry.plain || "",
              "คัดลอกเนื้อหาแบบ WordPress แล้ว — กด Ctrl+V วางได้เลย"
            );
          }} else if (entry[mode]) {{
            copyText(
              entry[mode],
              mode === "markdown" ? "คัดลอก Markdown แล้ว" : "คัดลอกบทความแล้ว"
            );
          }}
        }}
      }});

      const themes = ["auto", "light", "dark"];
      const themeLabels = {{ auto: "ธีม: อัตโนมัติ", light: "ธีม: สว่าง", dark: "ธีม: มืด" }};
      let currentTheme = localStorage.getItem("dk-theme") || "auto";

      function applyTheme(theme) {{
        currentTheme = themes.includes(theme) ? theme : "auto";
        if (currentTheme === "auto") {{
          document.documentElement.removeAttribute("data-theme");
        }} else {{
          document.documentElement.setAttribute("data-theme", currentTheme);
        }}
        themeToggle.textContent = themeLabels[currentTheme];
        try {{ localStorage.setItem("dk-theme", currentTheme); }} catch {{}}
      }}

      themeToggle.addEventListener("click", () => {{
        const next = themes[(themes.indexOf(currentTheme) + 1) % themes.length];
        applyTheme(next);
      }});
      applyTheme(currentTheme);
    }})();
  </script>
</body>
</html>
"""


def generate_article_banners(articles: list[Article], rebuild: bool = False) -> None:
    """Generate 1200x630 PNG cover banners for articles and prune orphan files."""
    BANNERS_DIR.mkdir(parents=True, exist_ok=True)
    browser_bin = find_browser_binary()
    expected_files: set[str] = set()

    for article in articles:
        filename = f"{article.article_id}.png"
        expected_files.add(filename)
        out_path = BANNERS_DIR / filename

        if rebuild or not out_path.exists():
            thai_date = format_thai_date(article.date_str)
            ok = render_banner_png(article, thai_date, out_path, browser_bin=browser_bin)
            if ok:
                print(f"Generated banner: site/banners/{filename}")

        if out_path.exists():
            article.banner_rel_path = f"banners/{filename}"

    # Clean up banner PNGs for drafts that no longer exist
    for existing in BANNERS_DIR.glob("*.png"):
        if existing.name not in expected_files:
            existing.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build static web portal and banner PNGs.")
    parser.add_argument(
        "--rebuild-banners",
        action="store_true",
        help="Force regeneration of all banner PNG files.",
    )
    args = parser.parse_args()

    articles = load_all_articles()
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    generate_article_banners(articles, rebuild=args.rebuild_banners)

    index_path = SITE_DIR / "index.html"
    index_path.write_text(build_html(articles), encoding="utf-8")
    print(f"Built {index_path.relative_to(BASE_DIR)} with {len(articles)} article(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
