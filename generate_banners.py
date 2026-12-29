#!/usr/bin/env python3
"""Generate crisp 1200x630 Thai Infographic/Banner PNG cover images for articles.

Uses headless Chromium/Chrome/Edge so Thai shaping, tone marks, vowels, and
ICU word-boundary line wrapping render cleanly without Pillow/libraqm glitches.
"""

from __future__ import annotations

import html
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

BANNER_WIDTH = 1200
BANNER_HEIGHT = 630

# Topic themes: (category_label_th, gradient_bg, accent_hex, badge_bg, svg_icon)
THEMES: dict[str, dict[str, str]] = {
    "security": {
        "label": "แจ้งเตือนภัยไซเบอร์",
        "bg": "linear-gradient(135deg, #0b1120 0%, #1e1b4b 52%, #450a0a 100%)",
        "glow1": "rgba(239, 68, 68, 0.28)",
        "glow2": "rgba(99, 102, 241, 0.25)",
        "accent": "#fb7185",
        "accent_strong": "#f43f5e",
        "badge_bg": "rgba(244, 63, 94, 0.2)",
        "badge_border": "rgba(251, 113, 133, 0.55)",
        "icon": """
          <svg viewBox="0 0 220 220" fill="none" xmlns="http://www.w3.org/2000/svg" width="220" height="220">
            <circle cx="110" cy="110" r="98" stroke="rgba(251,113,133,0.22)" stroke-width="2" stroke-dasharray="8 8"/>
            <circle cx="110" cy="110" r="76" fill="rgba(244,63,94,0.12)" stroke="rgba(251,113,133,0.4)" stroke-width="2"/>
            <path d="M110 42L162 64V109C162 145 139.5 174 110 184C80.5 174 58 145 58 109V64L110 42Z" fill="rgba(244,63,94,0.22)" stroke="#fb7185" stroke-width="5" stroke-linejoin="round"/>
            <path d="M110 82V118" stroke="#fff1f2" stroke-width="8" stroke-linecap="round"/>
            <circle cx="110" cy="140" r="5.5" fill="#fff1f2"/>
          </svg>
        """,
    },
    "ai": {
        "label": "AI & นวัตกรรมดิจิทัล",
        "bg": "linear-gradient(135deg, #090d1f 0%, #1e1b4b 48%, #0c4a6e 100%)",
        "glow1": "rgba(56, 189, 248, 0.30)",
        "glow2": "rgba(168, 85, 247, 0.28)",
        "accent": "#38bdf8",
        "accent_strong": "#0ea5e9",
        "badge_bg": "rgba(56, 189, 248, 0.18)",
        "badge_border": "rgba(56, 189, 248, 0.55)",
        "icon": """
          <svg viewBox="0 0 220 220" fill="none" xmlns="http://www.w3.org/2000/svg" width="220" height="220">
            <circle cx="110" cy="110" r="98" stroke="rgba(56,189,248,0.22)" stroke-width="2" stroke-dasharray="6 8"/>
            <circle cx="110" cy="110" r="76" fill="rgba(56,189,248,0.10)" stroke="rgba(125,211,252,0.38)" stroke-width="2"/>
            <path d="M110 46L122 92L168 104L122 116L110 162L98 116L52 104L98 92L110 46Z" fill="rgba(56,189,248,0.25)" stroke="#7dd3fc" stroke-width="4.5" stroke-linejoin="round"/>
            <path d="M156 54L161 70L177 75L161 80L156 96L151 80L135 75L151 70L156 54Z" fill="#c084fc"/>
            <circle cx="66" cy="150" r="7" fill="#38bdf8"/>
          </svg>
        """,
    },
    "productivity": {
        "label": "ทริกและเครื่องมือดิจิทัล",
        "bg": "linear-gradient(135deg, #07192f 0%, #0f3460 52%, #115e59 100%)",
        "glow1": "rgba(45, 212, 191, 0.28)",
        "glow2": "rgba(59, 130, 246, 0.26)",
        "accent": "#2dd4bf",
        "accent_strong": "#14b8a6",
        "badge_bg": "rgba(45, 212, 191, 0.18)",
        "badge_border": "rgba(45, 212, 191, 0.55)",
        "icon": """
          <svg viewBox="0 0 220 220" fill="none" xmlns="http://www.w3.org/2000/svg" width="220" height="220">
            <circle cx="110" cy="110" r="98" stroke="rgba(45,212,191,0.22)" stroke-width="2" stroke-dasharray="8 6"/>
            <rect x="48" y="58" width="124" height="104" rx="16" fill="rgba(45,212,191,0.14)" stroke="#5eead4" stroke-width="4.5"/>
            <line x1="48" y1="86" x2="172" y2="86" stroke="#5eead4" stroke-width="3.5"/>
            <circle cx="67" cy="72" r="4.5" fill="#5eead4"/>
            <circle cx="83" cy="72" r="4.5" fill="#99f6e4"/>
            <circle cx="99" cy="72" r="4.5" fill="#ccfbf1"/>
            <path d="M84 123L102 140L138 106" stroke="#f0fdfa" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
        """,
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
    """Build a self-contained 1200x630 HTML document for the article cover banner."""
    theme = THEMES[detect_theme_key(article)]
    headline = (article.cover_text or article.title).strip()
    # Adjust font size slightly based on headline length so it always fits cleanly
    hl_len = len(headline)
    if hl_len <= 48:
        hl_size = "52px"
    elif hl_len <= 78:
        hl_size = "44px"
    elif hl_len <= 110:
        hl_size = "37px"
    else:
        hl_size = "33px"

    sub_source = article.source_name or "คลังความรู้ทาง DIGITAL"
    kw_chips = "".join(
        f'<span class="chip">#{html.escape(k)}</span>' for k in article.keywords[:3]
    )

    return f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="utf-8">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Thai:wght@500;600;700;800&display=swap" rel="stylesheet">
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
      background: {theme["bg"]};
      color: #f8fafc;
      padding: 52px 64px 48px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      overflow: hidden;
    }}
    .grid-bg {{
      position: absolute;
      inset: 0;
      background-image:
        linear-gradient(rgba(255,255,255,0.04) 1px, transparent 1px),
        linear-gradient(90deg, rgba(255,255,255,0.04) 1px, transparent 1px);
      background-size: 48px 48px;
      mask-image: radial-gradient(circle at 75% 45%, black 15%, transparent 78%);
    }}
    .glow-1 {{
      position: absolute;
      width: 520px;
      height: 520px;
      border-radius: 50%;
      background: radial-gradient(circle, {theme["glow1"]} 0%, transparent 70%);
      top: -140px;
      right: -80px;
    }}
    .glow-2 {{
      position: absolute;
      width: 440px;
      height: 440px;
      border-radius: 50%;
      background: radial-gradient(circle, {theme["glow2"]} 0%, transparent 70%);
      bottom: -180px;
      left: -80px;
    }}
    .top-bar {{
      position: relative;
      z-index: 2;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .brand-pill {{
      display: inline-flex;
      align-items: center;
      gap: 12px;
      font-size: 22px;
      font-weight: 700;
      letter-spacing: 0.01em;
      color: #f8fafc;
    }}
    .brand-dot {{
      width: 14px;
      height: 14px;
      border-radius: 4px;
      background: {theme["accent"]};
      box-shadow: 0 0 18px {theme["accent"]};
    }}
    .cat-pill {{
      display: inline-flex;
      align-items: center;
      padding: 9px 22px;
      border-radius: 999px;
      background: {theme["badge_bg"]};
      border: 1.5px solid {theme["badge_border"]};
      color: #ffffff;
      font-size: 20px;
      font-weight: 700;
    }}
    .main {{
      position: relative;
      z-index: 2;
      display: grid;
      grid-template-columns: 1fr 240px;
      gap: 44px;
      align-items: center;
      margin: 10px 0;
    }}
    .headline-wrap {{
      display: flex;
      flex-direction: column;
      gap: 20px;
    }}
    .accent-line {{
      width: 84px;
      height: 6px;
      border-radius: 999px;
      background: linear-gradient(90deg, {theme["accent"]}, rgba(255,255,255,0.2));
    }}
    .headline {{
      font-size: {hl_size};
      font-weight: 800;
      line-height: 1.34;
      color: #ffffff;
      text-shadow: 0 4px 24px rgba(0,0,0,0.35);
      word-break: normal;
      overflow-wrap: break-word;
      text-wrap: balance;
    }}
    .icon-box {{
      display: flex;
      align-items: center;
      justify-content: center;
      filter: drop-shadow(0 16px 32px rgba(0,0,0,0.35));
    }}
    .footer {{
      position: relative;
      z-index: 2;
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-top: 1px solid rgba(255,255,255,0.14);
      padding-top: 20px;
      gap: 20px;
    }}
    .chips {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }}
    .chip {{
      font-size: 16px;
      font-weight: 600;
      color: rgba(241,245,249,0.9);
      background: rgba(255,255,255,0.08);
      border: 1px solid rgba(255,255,255,0.15);
      padding: 6px 14px;
      border-radius: 999px;
    }}
    .meta {{
      font-size: 18px;
      font-weight: 600;
      color: rgba(226,232,240,0.86);
      white-space: nowrap;
    }}
    .bottom-stripe {{
      position: absolute;
      left: 0;
      right: 0;
      bottom: 0;
      height: 8px;
      background: linear-gradient(90deg, {theme["accent_strong"]}, {theme["accent"]}, rgba(255,255,255,0.15));
    }}
  </style>
</head>
<body>
  <div class="canvas">
    <div class="grid-bg"></div>
    <div class="glow-1"></div>
    <div class="glow-2"></div>

    <div class="top-bar">
      <div class="brand-pill">
        <span class="brand-dot"></span>
        <span>คลังความรู้ทาง DIGITAL</span>
      </div>
      <div class="cat-pill">{html.escape(theme["label"])}</div>
    </div>

    <div class="main">
      <div class="headline-wrap">
        <div class="accent-line"></div>
        <h1 class="headline">{html.escape(headline)}</h1>
      </div>
      <div class="icon-box">
        {theme["icon"]}
      </div>
    </div>

    <div class="footer">
      <div class="chips">{kw_chips}</div>
      <div class="meta">{html.escape(thai_date)} · {html.escape(sub_source)}</div>
    </div>

    <div class="bottom-stripe"></div>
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
