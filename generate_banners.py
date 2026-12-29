#!/usr/bin/env python3
"""Generate magazine-grade 1200x630 Thai cover Banner PNGs for each article.

Combines curated studio 3D editorial cover artworks (assets/covers/*.jpg) with
crisp Prompt + Noto Sans Thai typography rendered via headless Chromium/Chrome/Edge.
"""

from __future__ import annotations

import base64
import hashlib
import html
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
COVERS_DIR = BASE_DIR / "assets" / "covers"

BANNER_WIDTH = 1200
BANNER_HEIGHT = 630

THEMES: dict[str, dict[str, Any]] = {
    "security": {
        "label": "แจ้งเตือนภัยไซเบอร์",
        "eyebrow": "CYBERSECURITY ALERT",
        "fallback_bg": "linear-gradient(135deg, #070b18 0%, #1d1538 55%, #450a18 100%)",
        "scrim": (
            "linear-gradient(96deg, rgba(6, 9, 20, 0.94) 0%, "
            "rgba(9, 13, 28, 0.85) 45%, rgba(12, 16, 34, 0.42) 66%, "
            "rgba(12, 16, 34, 0.08) 100%)"
        ),
        "accent": "#fb7185",
        "accent_strong": "#f43f5e",
        "accent_glow": "rgba(244, 63, 94, 0.45)",
        "badge_bg": "rgba(244, 63, 94, 0.22)",
        "badge_border": "rgba(251, 113, 133, 0.65)",
        "covers": ("security-1.jpg", "security-2.jpg"),
    },
    "ai": {
        "label": "AI & นวัตกรรมดิจิทัล",
        "eyebrow": "AI & SMART WORK",
        "fallback_bg": "linear-gradient(135deg, #060b1d 0%, #17194a 52%, #0a3c63 100%)",
        "scrim": (
            "linear-gradient(96deg, rgba(5, 9, 24, 0.94) 0%, "
            "rgba(8, 13, 34, 0.84) 45%, rgba(10, 18, 44, 0.40) 66%, "
            "rgba(10, 18, 44, 0.06) 100%)"
        ),
        "accent": "#38bdf8",
        "accent_strong": "#0ea5e9",
        "accent_glow": "rgba(56, 189, 248, 0.45)",
        "badge_bg": "rgba(14, 165, 233, 0.22)",
        "badge_border": "rgba(125, 211, 252, 0.65)",
        "covers": ("ai-1.jpg", "ai-2.jpg"),
    },
    "productivity": {
        "label": "ทริกและเครื่องมือดิจิทัล",
        "eyebrow": "DIGITAL PRODUCTIVITY",
        "fallback_bg": "linear-gradient(135deg, #051324 0%, #0d2f54 52%, #0f4c4c 100%)",
        "scrim": (
            "linear-gradient(96deg, rgba(4, 13, 26, 0.94) 0%, "
            "rgba(6, 20, 38, 0.84) 45%, rgba(8, 26, 46, 0.40) 66%, "
            "rgba(8, 26, 46, 0.06) 100%)"
        ),
        "accent": "#2dd4bf",
        "accent_strong": "#14b8a6",
        "accent_glow": "rgba(45, 212, 191, 0.45)",
        "badge_bg": "rgba(20, 184, 166, 0.22)",
        "badge_border": "rgba(94, 234, 212, 0.65)",
        "covers": ("productivity-1.jpg", "productivity-2.jpg"),
    },
}


def detect_theme_key(article: Any) -> str:
    """Choose visual banner theme based on article title, keywords, and source."""
    text = (
        f"{article.title} {article.cover_text} "
        f"{' '.join(article.keywords)} {article.source_name}"
    ).lower()

    security_terms = (
        "มัลแวร์", "ฟิชชิง", "ช่องโหว่", "แฮก", "โทรจัน", "มิจฉาชีพ", "ภัยไซเบอร์",
        "malware", "phishing", "ransomware", "trojan", "rat", "zero-day",
        "vulnerability", "attack", "scam", "exploit", "hacker news", "bleepingcomputer",
    )
    ai_terms = (
        "gemini", "chatgpt", "copilot", "openai", "claude", "ai ", " ai",
        "เอเจนต์", "ปัญญาประดิษฐ์", "skills", "llm",
    )

    if any(t in text for t in security_terms):
        return "security"
    if any(t in text for t in ai_terms):
        return "ai"
    return "productivity"


def pick_cover_data_uri(theme_key: str, article_id: str) -> str:
    """Pick a deterministic 3D studio cover image for the article and encode as data URI."""
    covers = THEMES[theme_key]["covers"]
    digest = int(hashlib.sha256(article_id.encode("utf-8")).hexdigest(), 16)
    chosen_name = covers[digest % len(covers)]
    cover_path = COVERS_DIR / chosen_name
    if not cover_path.exists():
        for alt in covers:
            alt_path = COVERS_DIR / alt
            if alt_path.exists():
                cover_path = alt_path
                break
        else:
            return ""

    mime = "image/png" if cover_path.suffix.lower() == ".png" else "image/jpeg"
    b64 = base64.b64encode(cover_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def find_browser_binary() -> str | None:
    """Locate Chrome, Chromium, or Edge binary across Linux, macOS, and Windows."""
    env_bin = os.environ.get("CHROME_BIN", "").strip()
    if env_bin and Path(env_bin).exists():
        return env_bin

    candidates = [
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "msedge",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for cand in candidates:
        if Path(cand).exists():
            return cand
        found = shutil.which(cand)
        if found:
            return found
    return None


def build_banner_html(article: Any, thai_date: str) -> str:
    """Build a self-contained 1200x630 editorial magazine cover HTML document."""
    theme_key = detect_theme_key(article)
    theme = THEMES[theme_key]
    cover_uri = pick_cover_data_uri(theme_key, article.article_id)

    headline = (article.cover_text or article.title).strip()
    hl_len = len(headline)
    if hl_len <= 44:
        hl_size = "52px"
    elif hl_len <= 72:
        hl_size = "44px"
    elif hl_len <= 105:
        hl_size = "37px"
    else:
        hl_size = "33px"

    sub_source = article.source_name or "คลังความรู้ทาง DIGITAL"
    kw_chips = "".join(
        f'<span class="chip">#{html.escape(k)}</span>' for k in article.keywords[:3]
    )

    bg_img_html = (
        f'<img class="bg-art" src="{cover_uri}" alt="">' if cover_uri else ""
    )

    return f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="utf-8">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Thai:wght@400;500;600;700&family=Prompt:wght@600;700;800&display=swap" rel="stylesheet">
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: {BANNER_WIDTH}px;
      height: {BANNER_HEIGHT}px;
      overflow: hidden;
      font-family: "Noto Sans Thai", "Leelawadee UI", "Tahoma", sans-serif;
    }}
    .canvas {{
      position: relative;
      width: 100%;
      height: 100%;
      background: {theme["fallback_bg"]};
      color: #ffffff;
      padding: 48px 58px 42px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      overflow: hidden;
    }}
    .bg-art {{
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      object-fit: cover;
      object-position: center right;
      z-index: 0;
    }}
    .scrim {{
      position: absolute;
      inset: 0;
      background: {theme["scrim"]};
      z-index: 1;
    }}
    .vignette {{
      position: absolute;
      inset: 0;
      background:
        linear-gradient(180deg, rgba(4, 7, 16, 0.35) 0%, transparent 26%, transparent 72%, rgba(4, 7, 16, 0.72) 100%);
      z-index: 1;
    }}
    .frame-border {{
      position: absolute;
      inset: 14px;
      border-radius: 18px;
      border: 1px solid rgba(255, 255, 255, 0.14);
      pointer-events: none;
      z-index: 3;
    }}
    .top-bar {{
      position: relative;
      z-index: 4;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .masthead {{
      display: inline-flex;
      align-items: center;
      gap: 14px;
    }}
    .masthead-mark {{
      width: 42px;
      height: 42px;
      border-radius: 12px;
      background: linear-gradient(135deg, {theme["accent_strong"]}, {theme["accent"]});
      box-shadow: 0 0 24px {theme["accent_glow"]};
      display: grid;
      place-items: center;
      font-family: "Prompt", sans-serif;
      font-size: 16px;
      font-weight: 800;
      color: #060b18;
      letter-spacing: -0.02em;
    }}
    .masthead-text {{
      display: flex;
      flex-direction: column;
      gap: 1px;
    }}
    .masthead-title {{
      font-family: "Prompt", "Noto Sans Thai", sans-serif;
      font-size: 20px;
      font-weight: 700;
      letter-spacing: 0.01em;
      color: #f8fafc;
      line-height: 1.2;
    }}
    .masthead-sub {{
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.18em;
      color: {theme["accent"]};
    }}
    .cat-pill {{
      display: inline-flex;
      align-items: center;
      gap: 9px;
      padding: 9px 20px;
      border-radius: 999px;
      background: {theme["badge_bg"]};
      border: 1.5px solid {theme["badge_border"]};
      backdrop-filter: blur(12px);
      color: #ffffff;
      font-family: "Prompt", "Noto Sans Thai", sans-serif;
      font-size: 17px;
      font-weight: 600;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.28);
    }}
    .cat-dot {{
      width: 9px;
      height: 9px;
      border-radius: 50%;
      background: {theme["accent"]};
      box-shadow: 0 0 12px {theme["accent"]};
    }}
    .content-zone {{
      position: relative;
      z-index: 4;
      max-width: 710px;
      display: flex;
      flex-direction: column;
      gap: 18px;
      margin: 6px 0;
    }}
    .accent-bar {{
      display: flex;
      align-items: center;
      gap: 12px;
    }}
    .accent-line {{
      width: 56px;
      height: 5px;
      border-radius: 999px;
      background: linear-gradient(90deg, {theme["accent_strong"]}, {theme["accent"]});
      box-shadow: 0 0 16px {theme["accent_glow"]};
    }}
    .eyebrow {{
      font-size: 13px;
      font-weight: 700;
      letter-spacing: 0.16em;
      color: rgba(226, 232, 240, 0.85);
    }}
    .headline {{
      font-family: "Prompt", "Noto Sans Thai", sans-serif;
      font-size: {hl_size};
      font-weight: 700;
      line-height: 1.32;
      color: #ffffff;
      text-shadow: 0 4px 28px rgba(0, 0, 0, 0.55);
      word-break: normal;
      overflow-wrap: break-word;
      text-wrap: balance;
    }}
    .footer {{
      position: relative;
      z-index: 4;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 18px;
      padding: 14px 20px;
      border-radius: 14px;
      background: rgba(8, 13, 28, 0.56);
      border: 1px solid rgba(255, 255, 255, 0.13);
      backdrop-filter: blur(12px);
    }}
    .chips {{
      display: flex;
      flex-wrap: nowrap;
      gap: 10px;
      overflow: hidden;
    }}
    .chip {{
      font-size: 15px;
      font-weight: 600;
      color: rgba(241, 245, 249, 0.94);
      background: rgba(255, 255, 255, 0.10);
      border: 1px solid rgba(255, 255, 255, 0.16);
      padding: 5px 13px;
      border-radius: 999px;
      white-space: nowrap;
    }}
    .meta {{
      font-size: 16px;
      font-weight: 600;
      color: rgba(226, 232, 240, 0.92);
      white-space: nowrap;
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }}
    .meta-sep {{
      color: {theme["accent"]};
    }}
    .bottom-glow {{
      position: absolute;
      left: 14px;
      right: 14px;
      bottom: 14px;
      height: 5px;
      border-radius: 0 0 18px 18px;
      background: linear-gradient(90deg, {theme["accent_strong"]}, {theme["accent"]}, transparent 80%);
      z-index: 5;
    }}
  </style>
</head>
<body>
  <div class="canvas">
    {bg_img_html}
    <div class="scrim"></div>
    <div class="vignette"></div>
    <div class="frame-border"></div>

    <div class="top-bar">
      <div class="masthead">
        <div class="masthead-mark">DK</div>
        <div class="masthead-text">
          <div class="masthead-title">คลังความรู้ทาง DIGITAL</div>
          <div class="masthead-sub">DIGITAL KNOWLEDGE DIGEST</div>
        </div>
      </div>
      <div class="cat-pill">
        <span class="cat-dot"></span>
        <span>{html.escape(theme["label"])}</span>
      </div>
    </div>

    <div class="content-zone">
      <div class="accent-bar">
        <div class="accent-line"></div>
        <div class="eyebrow">{html.escape(theme["eyebrow"])}</div>
      </div>
      <h1 class="headline">{html.escape(headline)}</h1>
    </div>

    <div class="footer">
      <div class="chips">{kw_chips}</div>
      <div class="meta">
        <span>{html.escape(thai_date)}</span>
        <span class="meta-sep">•</span>
        <span>{html.escape(sub_source)}</span>
      </div>
    </div>

    <div class="bottom-glow"></div>
  </div>
</body>
</html>
"""


def render_banner_png(
    article: Any,
    thai_date: str,
    output_path: Path,
    browser_bin: str | None = None,
) -> bool:
    """Render a 1200x630 PNG banner using headless Chrome/Edge."""
    binary = browser_bin or find_browser_binary()
    if not binary:
        logger.warning("No headless Chrome/Edge binary found; skipping banner PNG generation.")
        return False

    output_path.parent.mkdir(parents=True, exist_ok=True)
    html_content = build_banner_html(article, thai_date)

    with tempfile.TemporaryDirectory() as tmpdir:
        html_file = Path(tmpdir) / "banner.html"
        html_file.write_text(html_content, encoding="utf-8")
        file_url = html_file.as_uri()

        cmd = [
            binary,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--window-size={BANNER_WIDTH},{BANNER_HEIGHT}",
            "--virtual-time-budget=5000",
            f"--screenshot={output_path}",
            file_url,
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            if output_path.exists() and output_path.stat().st_size > 1000:
                return True
            logger.warning(
                "Headless browser did not produce banner %s (rc=%s): %s",
                output_path.name,
                proc.returncode,
                (proc.stderr or "")[:300],
            )
            return False
        except Exception as exc:
            logger.warning("Failed to render banner %s: %s", output_path.name, exc)
            return False
