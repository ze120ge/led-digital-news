#!/usr/bin/env python3
"""Fetch latest digital/IT news from trusted RSS feeds and summarize into Thai drafts.

Designed for the "คลังความรู้ทาง DIGITAL" category.
Supports free OpenRouter models (via OPENROUTER_API_KEY, no credit card required)
and Google Gemini API (via GEMINI_API_KEY), saving formatted Markdown articles
to drafts/YYYY-MM-DD.md while tracking processed URLs in history.json.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from calendar import timegm
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import requests
from bs4 import BeautifulSoup

# Ensure UTF-8 output on Windows consoles as well as Linux runners
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
HISTORY_FILE = BASE_DIR / "history.json"
DRAFTS_DIR = BASE_DIR / "drafts"
BANGKOK_TZ = timezone(timedelta(hours=7))

DEFAULT_LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "auto").strip().lower()
DEFAULT_GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
DEFAULT_OPENROUTER_MODEL = os.environ.get(
    "OPENROUTER_MODEL", "google/gemma-4-31b-it:free"
)
OPENROUTER_FALLBACK_MODELS: tuple[str, ...] = (
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "z-ai/glm-5.3:free",
    "particle-ai/particle-1:free",
    "openrouter/free",
)
OPENROUTER_ENDPOINT = os.environ.get(
    "OPENROUTER_ENDPOINT",
    "https://openrouter.ai/api/v1/chat/completions",
)
DEFAULT_MAX_ARTICLES = int(os.environ.get("MAX_ARTICLES", "2"))
HTTP_TIMEOUT = 20
MAX_FEED_ITEMS_PER_SOURCE = 8
MAX_CANDIDATES_FOR_SELECTION = 20
MAX_SOURCE_TEXT_CHARS = 10000

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
RSS_USER_AGENT = "Mozilla/5.0 (compatible; DigitalKnowledgeBot/1.0)"

# Verified, authoritative RSS feeds covering cybersecurity alerts, Windows 11,
# browsers, Google Workspace, Thai IT/security news, and safe AI usage.
# Note: ThaiCERT's public website is behind bot protection without a public RSS feed,
# so TechTalkThai is included for Thai-context security/IT coverage alongside global official blogs.
RSS_FEEDS: list[dict[str, str]] = [
    {
        "name": "The Hacker News",
        "url": "https://feeds.feedburner.com/TheHackersNews",
        "category": "cybersecurity",
    },
    {
        "name": "BleepingComputer",
        "url": "https://www.bleepingcomputer.com/feed/",
        "category": "cybersecurity",
    },
    {
        "name": "TechTalkThai",
        "url": "https://www.techtalkthai.com/feed/",
        "category": "thai_it",
    },
    {
        "name": "Microsoft Windows Blog",
        "url": "https://blogs.windows.com/feed/",
        "category": "windows",
    },
    {
        "name": "Microsoft 365 Blog",
        "url": "https://www.microsoft.com/en-us/microsoft-365/blog/feed/",
        "category": "productivity",
    },
    {
        "name": "Microsoft Security Blog",
        "url": "https://www.microsoft.com/en-us/security/blog/feed/",
        "category": "cybersecurity",
    },
    {
        "name": "Google Workspace Updates",
        "url": "https://workspaceupdates.googleblog.com/feeds/posts/default?alt=rss",
        "category": "workspace",
    },
    {
        "name": "Google Chrome Blog",
        "url": "https://blog.google/products/chrome/rss/",
        "category": "browser",
    },
    {
        "name": "Google Online Security Blog",
        "url": "https://security.googleblog.com/feeds/posts/default?alt=rss",
        "category": "cybersecurity",
    },
]

# Keywords that indicate high relevance to general office personnel
RELEVANT_KEYWORDS: dict[str, int] = {
    # Security & Scams
    "phishing": 4,
    "scam": 4,
    "malware": 4,
    "ransomware": 3,
    "trojan": 3,
    "infostealer": 3,
    "fake": 3,
    "spoof": 3,
    "password": 4,
    "passkey": 4,
    "2fa": 4,
    "mfa": 4,
    "two-factor": 4,
    "account takeover": 3,
    "privacy": 3,
    "security update": 3,
    "zero-day": 3,
    "ฟิชชิง": 5,
    "มัลแวร์": 5,
    "หลอกลวง": 5,
    "มิจฉาชีพ": 5,
    "ภัยไซเบอร์": 5,
    "รหัสผ่าน": 4,
    "แฮก": 4,
    "thaicert": 5,
    "สกมช": 5,
    # Everyday Tools
    "windows 11": 5,
    "windows": 3,
    "chrome": 4,
    "edge": 4,
    "browser": 3,
    "extension": 3,
    "google workspace": 5,
    "gmail": 4,
    "google drive": 4,
    "google docs": 4,
    "google sheets": 4,
    "google meet": 4,
    "microsoft 365": 4,
    "outlook": 4,
    "teams": 3,
    "excel": 3,
    "word": 2,
    "line": 4,
    "ไลน์": 5,
    "pdf": 3,
    "qr code": 4,
    # Safe AI usage
    "ai": 3,
    "copilot": 3,
    "gemini": 3,
    "chatgpt": 3,
    "deepfake": 4,
    "prompt injection": 3,
    "safe": 2,
    "safety": 3,
    "tips": 3,
    "how to": 3,
    "protect": 3,
    "update": 2,
}

# Keywords that are usually too low-level / developer-only for general staff
LOW_PRIORITY_KEYWORDS: tuple[str, ...] = (
    "kubernetes",
    "terraform",
    "docker",
    "linux kernel",
    "bgp",
    "cisco ios",
    "fortigate",
    "palo alto",
    "ivanti",
    "vmware esxi",
    "active directory forest",
    "sdk",
    "graphql",
    "rust crate",
    "npm package",
    "pypi",
    "ci/cd",
    "devops",
    "windows insider",
    "insider preview",
    "canary channel",
    "dev channel",
    "beta channel",
    "experimental build",
    "weekly recap",
)

TRACKING_QUERY_PREFIXES = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid", "ref")


@dataclass
class NewsCandidate:
    title: str
    url: str
    normalized_url: str
    source: str
    category: str
    published: str
    published_ts: float
    summary: str
    relevance_score: int = 0


def normalize_url(url: str) -> str:
    """Normalize a URL by removing tracking parameters and trailing slashes."""
    url = url.strip()
    if not url:
        return ""
    parts = urlsplit(url)
    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith(TRACKING_QUERY_PREFIXES)
    ]
    clean_path = parts.path.rstrip("/") or "/"
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            clean_path,
            urlencode(filtered_query),
            "",
        )
    )


def strip_html(raw_html: str) -> str:
    """Convert HTML snippet to clean plain text."""
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(separator=" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def load_history(path: Path = HISTORY_FILE) -> list[str]:
    """Load previously processed URLs from history.json."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Failed to read %s (%s); starting with empty history.", path, exc)
        return []

    if not isinstance(data, list):
        logger.warning("%s is not a JSON list; resetting in memory.", path)
        return []

    urls: list[str] = []
    for item in data:
        if isinstance(item, str) and item.strip():
            urls.append(item.strip())
        elif isinstance(item, dict) and isinstance(item.get("url"), str):
            urls.append(item["url"].strip())
    return urls


def save_history(urls: list[str], path: Path = HISTORY_FILE) -> None:
    """Persist processed URLs to history.json (preserving insertion order)."""
    seen: set[str] = set()
    deduped: list[str] = []
    for u in urls:
        norm = normalize_url(u)
        if norm and norm not in seen:
            seen.add(norm)
            deduped.append(u)
    path.write_text(
        json.dumps(deduped, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def compute_relevance_score(title: str, summary: str, category: str) -> int:
    """Heuristically score how useful a news item is for general office staff."""
    haystack = f"{title} {summary}".lower()
    score = 0

    for kw, weight in RELEVANT_KEYWORDS.items():
        if kw in haystack:
            score += weight

    for kw in LOW_PRIORITY_KEYWORDS:
        if kw in haystack:
            score -= 4

    if category in ("windows", "workspace", "browser", "productivity"):
        score += 2

    return score


def parse_published_timestamp(entry: Any) -> tuple[str, float]:
    """Extract ISO date string and unix timestamp from a feedparser entry."""
    for attr in ("published_parsed", "updated_parsed"):
        parsed = getattr(entry, attr, None)
        if parsed:
            ts = float(timegm(parsed))
            dt = datetime.fromtimestamp(ts, tz=BANGKOK_TZ)
            return dt.strftime("%Y-%m-%d"), ts
    now = datetime.now(tz=BANGKOK_TZ)
    return now.strftime("%Y-%m-%d"), now.timestamp()


def fetch_rss_candidates(
    seen_normalized_urls: set[str],
    lookback_days: int = 21,
) -> list[NewsCandidate]:
    """Fetch recent, unseen news items across all configured RSS feeds."""
    candidates: list[NewsCandidate] = []
    batch_seen: set[str] = set(seen_normalized_urls)
    cutoff_ts = (datetime.now(tz=timezone.utc) - timedelta(days=lookback_days)).timestamp()

    session = requests.Session()
    session.headers.update({"User-Agent": RSS_USER_AGENT})

    for feed_cfg in RSS_FEEDS:
        name = feed_cfg["name"]
        url = feed_cfg["url"]
        category = feed_cfg["category"]

        try:
            resp = session.get(url, timeout=HTTP_TIMEOUT)
            if resp.status_code == 403:
                resp = session.get(url, headers={"User-Agent": USER_AGENT}, timeout=HTTP_TIMEOUT)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except Exception as exc:
            logger.warning("Skipping feed '%s' (%s): %s", name, url, exc)
            continue

        if parsed.bozo and not parsed.entries:
            logger.warning("Feed '%s' returned malformed/empty data.", name)
            continue

        added_from_feed = 0
        for entry in parsed.entries[: MAX_FEED_ITEMS_PER_SOURCE * 2]:
            link = (getattr(entry, "link", "") or "").strip()
            title = strip_html(getattr(entry, "title", "") or "")
            if not link or not title:
                continue

            norm_url = normalize_url(link)
            if not norm_url or norm_url in batch_seen:
                continue

            published_str, published_ts = parse_published_timestamp(entry)
            if published_ts < cutoff_ts:
                continue

            # Prefer fuller content if available in RSS, otherwise summary
            raw_summary = ""
            content_list = getattr(entry, "content", None)
            if content_list and isinstance(content_list, list):
                raw_summary = content_list[0].get("value", "") or ""
            if not raw_summary:
                raw_summary = getattr(entry, "summary", "") or getattr(entry, "description", "") or ""
            summary = strip_html(raw_summary)[:1500]

            score = compute_relevance_score(title, summary, category)
            candidates.append(
                NewsCandidate(
                    title=title,
                    url=link,
                    normalized_url=norm_url,
                    source=name,
                    category=category,
                    published=published_str,
                    published_ts=published_ts,
                    summary=summary,
                    relevance_score=score,
                )
            )
            batch_seen.add(norm_url)
            added_from_feed += 1
            if added_from_feed >= MAX_FEED_ITEMS_PER_SOURCE:
                break

        logger.info("Fetched %d unseen candidate(s) from %s", added_from_feed, name)

    # Sort primarily by relevance score, secondarily by recency
    candidates.sort(key=lambda c: (c.relevance_score, c.published_ts), reverse=True)
    return candidates


def fetch_article_text(candidate: NewsCandidate) -> str:
    """Fetch and extract readable article text from the original webpage.

    Falls back cleanly to the RSS summary if the webpage blocks scraping.
    """
    try:
        resp = requests.get(
            candidate.url,
            headers={"User-Agent": USER_AGENT},
            timeout=HTTP_TIMEOUT,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "aside", "form"]):
            tag.decompose()

        container = soup.find("article") or soup.find("main") or soup.body
        if container:
            paragraphs = [
                re.sub(r"\s+", " ", p.get_text(" ", strip=True))
                for p in container.find_all(["h1", "h2", "h3", "p", "li"])
            ]
            # Filter out tiny menu/UI fragments
            meaningful = [p for p in paragraphs if len(p) >= 35]
            extracted = "\n".join(meaningful)
            if len(extracted) >= 400:
                return extracted[:MAX_SOURCE_TEXT_CHARS]
    except Exception as exc:
        logger.warning(
            "Could not scrape full webpage for '%s' (%s); using RSS summary instead.",
            candidate.title,
            exc,
        )

    return candidate.summary[:MAX_SOURCE_TEXT_CHARS]


def _extract_json_block(text: str) -> Any:
    """Parse JSON from a model response that may be wrapped in markdown fences."""
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    return json.loads(cleaned)


class LLMClient:
    """Unified text generation client supporting OpenRouter (free) and Gemini API."""

    def __init__(self, provider: str = DEFAULT_LLM_PROVIDER) -> None:
        self.openrouter_api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        self.gemini_api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        self.openrouter_model = DEFAULT_OPENROUTER_MODEL
        self.gemini_model = DEFAULT_GEMINI_MODEL
        self._gemini_client: Any = None

        if provider == "openrouter":
            if not self.openrouter_api_key:
                raise RuntimeError("LLM_PROVIDER=openrouter requires OPENROUTER_API_KEY.")
            self.primary = "openrouter"
        elif provider == "gemini":
            if not self.gemini_api_key:
                raise RuntimeError("LLM_PROVIDER=gemini requires GEMINI_API_KEY.")
            self.primary = "gemini"
        else:
            # auto: prefer OpenRouter free tier when OPENROUTER_API_KEY is set,
            # otherwise fall back to Gemini API when GEMINI_API_KEY is set.
            if self.openrouter_api_key:
                self.primary = "openrouter"
            elif self.gemini_api_key:
                self.primary = "gemini"
            else:
                raise RuntimeError(
                    "Neither OPENROUTER_API_KEY nor GEMINI_API_KEY is set in environment variables."
                )

        logger.info(
            "Initialized LLMClient (primary=%s, model=%s)",
            self.primary,
            self.openrouter_model if self.primary == "openrouter" else self.gemini_model,
        )

    def _call_openrouter(
        self,
        prompt: str,
        system_instruction: str = "",
        temperature: float = 0.3,
        model_override: str | None = None,
    ) -> str:
        messages: list[dict[str, str]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        headers = {
            "Authorization": f"Bearer {self.openrouter_api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/ze120ge/led-digital-news",
            "X-Title": "LED Digital Knowledge Digest",
        }
        payload = {
            "model": model_override or self.openrouter_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": 6000,
            "reasoning": {"effort": "low"},
        }
        resp = requests.post(
            OPENROUTER_ENDPOINT,
            headers=headers,
            json=payload,
            timeout=120,
        )
        # If a provider rejects the reasoning parameter, retry once without it
        if resp.status_code == 400 and "reasoning" in resp.text.lower():
            payload.pop("reasoning", None)
            resp = requests.post(
                OPENROUTER_ENDPOINT,
                headers=headers,
                json=payload,
                timeout=120,
            )
        if not resp.ok:
            raise RuntimeError(f"OpenRouter HTTP {resp.status_code}: {resp.text[:500]}")

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"OpenRouter returned no choices: {str(data)[:300]}")
        message = choices[0].get("message") or {}
        content = (message.get("content") or "").strip()
        if not content:
            raise RuntimeError(
                f"OpenRouter returned empty content (finish_reason={choices[0].get('finish_reason')})."
            )
        logger.info("OpenRouter succeeded with model=%s", data.get("model", payload["model"]))
        return content

    def _call_gemini(
        self,
        prompt: str,
        system_instruction: str = "",
        temperature: float = 0.3,
    ) -> str:
        from google import genai
        from google.genai import types

        if self._gemini_client is None:
            self._gemini_client = genai.Client(api_key=self.gemini_api_key)

        config = types.GenerateContentConfig(
            system_instruction=system_instruction or None,
            temperature=temperature,
        )
        response = self._gemini_client.models.generate_content(
            model=self.gemini_model,
            contents=prompt,
            config=config,
        )
        text = (response.text or "").strip()
        if not text:
            raise RuntimeError("Gemini returned an empty response.")
        return text

    def generate(
        self,
        prompt: str,
        system_instruction: str = "",
        temperature: float = 0.3,
    ) -> str:
        last_error: Exception | None = None

        if self.primary == "openrouter":
            models_to_try: list[str] = [self.openrouter_model]
            for m in OPENROUTER_FALLBACK_MODELS:
                if m not in models_to_try:
                    models_to_try.append(m)

            for idx, model_id in enumerate(models_to_try, start=1):
                try:
                    return self._call_openrouter(
                        prompt, system_instruction, temperature, model_override=model_id
                    )
                except Exception as exc:
                    last_error = exc
                    logger.warning(
                        "OpenRouter model '%s' (%d/%d) failed: %s",
                        model_id,
                        idx,
                        len(models_to_try),
                        exc,
                    )
                    if idx < len(models_to_try):
                        time.sleep(3)
            raise RuntimeError(
                f"Failed to generate content across all OpenRouter free models: {last_error}"
            )

        for attempt in range(1, 4):
            try:
                return self._call_gemini(prompt, system_instruction, temperature)
            except Exception as exc:
                last_error = exc
                wait_seconds = attempt * 6
                logger.warning(
                    "LLM (gemini) attempt %d/3 failed (%s). Retrying in %ds...",
                    attempt,
                    exc,
                    wait_seconds,
                )
                time.sleep(wait_seconds)

        # Optional cross-provider fallback if both keys are configured
        if self.openrouter_api_key:
            logger.warning("Falling back to OpenRouter after Gemini failure.")
            return self._call_openrouter(prompt, system_instruction, temperature)

        raise RuntimeError(f"Failed to generate content after 3 attempts: {last_error}")


def select_best_articles(
    llm: LLMClient,
    candidates: list[NewsCandidate],
    max_articles: int,
) -> list[NewsCandidate]:
    """Use LLM to pick the 1-2 most practical articles for general office staff."""
    shortlist = candidates[:MAX_CANDIDATES_FOR_SELECTION]
    if len(shortlist) <= max_articles:
        return shortlist

    items_payload = [
        {
            "index": idx,
            "source": item.source,
            "published": item.published,
            "title": item.title,
            "summary": item.summary[:220],
        }
        for idx, item in enumerate(shortlist)
    ]

    prompt = f"""คุณคือบรรณาธิการหมวด "คลังความรู้ทาง DIGITAL" สำหรับสื่อสารให้ความรู้บุคลากรทั่วไปในองค์กร (ไม่ใช่โปรแกรมเมอร์หรือวิศวกรระบบ)

กรุณาคัดเลือกข่าวที่เหมาะสมและเป็นประโยชน์ที่สุดจำนวน {max_articles} เรื่อง จากรายการด้านล่าง โดยมีเกณฑ์ดังนี้:
1. เน้นเรื่องที่บุคลากรทั่วไปนำไปปรับใช้ได้จริงทันที เช่น:
   - แจ้งเตือนภัยฟิชชิง (Phishing), มัลแวร์, ภัยไซเบอร์ หรือกลโกงออนไลน์ที่กระทบผู้ใช้ทั่วไป
   - ทริกและฟีเจอร์ใหม่ที่เป็นประโยชน์ของ Windows 11, Google Chrome, Microsoft Edge, Google Workspace, Microsoft 365, LINE
   - แนวทางการใช้ AI (เช่น Gemini, Copilot, ChatGPT) อย่างปลอดภัยและมีประสิทธิภาพในที่ทำงาน
2. หลีกเลี่ยงข่าวเฉพาะทางระดับวิศวกรระบบ/เซิร์ฟเวอร์/นักพัฒนาซอฟต์แวร์ หรือข่าวประกาศเชิงธุรกิจที่ไม่มีประโยชน์เชิงปฏิบัติกับผู้ใช้ทั่วไป
3. ถ้าคัดเลือก 2 เรื่อง ควรเลือกหัวข้อที่ไม่ซ้ำซ้อนกัน (เช่น 1 เรื่องเตือนภัย/ความปลอดภัย และ 1 เรื่องทริกการใช้งานหรือ AI) และหลีกเลี่ยงเรื่องเดียวกันจากคนละสำนักข่าว

ตอบกลับเป็น JSON Object เท่านั้น ในรูปแบบ:
{{"selected_indices": [0, 3], "reason": "เหตุผลสั้นๆ"}}

รายการข่าว:
{json.dumps(items_payload, ensure_ascii=False, indent=2)}
"""

    try:
        raw_text = llm.generate(prompt=prompt, temperature=0.2)
        data = _extract_json_block(raw_text)
        indices = data.get("selected_indices", [])
        selected: list[NewsCandidate] = []
        used: set[int] = set()
        for idx in indices:
            if isinstance(idx, int) and 0 <= idx < len(shortlist) and idx not in used:
                selected.append(shortlist[idx])
                used.add(idx)
            if len(selected) >= max_articles:
                break
        if selected:
            logger.info("LLM selected %d article(s): %s", len(selected), data.get("reason", ""))
            return selected
    except Exception as exc:
        logger.warning("LLM article selection failed (%s); falling back to top-scored candidates.", exc)

    return shortlist[:max_articles]


def summarize_article_thai(
    llm: LLMClient,
    candidate: NewsCandidate,
    article_text: str,
) -> str:
    """Draft a 400-500 word formal Thai article grounded strictly in source text."""
    system_instruction = (
        "คุณคือบรรณาธิการและนักเขียนบทความด้านเทคโนโลยีดิจิทัลชาวไทยมืออาชีพ "
        "ประจำหมวด 'คลังความรู้ทาง DIGITAL' สำหรับเผยแพร่ให้ความรู้แก่บุคลากรทั่วไปในหน่วยงานภาครัฐและองค์กร "
        "คุณเขียนภาษาไทยทางการที่สละสลวย เป็นธรรมชาติ อ่านลื่นไหลเหมือนบทความข่าวไอทีคุณภาพสูงในไทย "
        "ไม่แปลตรงตัวคำต่อคำจากภาษาอังกฤษ สะกดคำไทยถูกต้องแม่นยำตามพจนานุกรมราชบัณฑิตยสถาน "
        "และยึดหลักความถูกต้องอย่างเคร่งครัด: ห้ามแต่งเติมข้อมูล ตัวเลข สถิติ ชื่อฟีเจอร์ ขั้นตอน หรือคำแนะนำที่ไม่มีในข้อมูลต้นฉบับ"
    )

    prompt = f"""จงเรียบเรียงบทความภาษาไทยจากข้อมูลข่าวต้นฉบับด้านล่าง โดยปฏิบัติตามข้อกำหนดทุกข้ออย่างเคร่งครัด:

ข้อกำหนดด้านภาษาและคุณภาพงานเขียน:
1. เขียนด้วยภาษาไทยทางการที่อ่านง่าย สละสลวย เป็นธรรมชาติ (เรียบเรียงใหม่ด้วยสำนวนภาษาไทยที่ถูกต้อง ห้ามแปลตรงตัวแบบคำต่อคำจากภาษาอังกฤษ เช่น ห้ามแปล "without thinking twice" เป็น "ไม่คิดสองครั้ง" และห้ามแปล "zero-day vulnerability" เป็น "ช่องโหว่ข้ามวันศูนย์")
2. ตรวจสอบการสะกดคำภาษาไทยทุกคำให้ถูกต้องแม่นยำ ไม่มีคำซ้ำ คำแปลกประหลาด หรือคำภาษาต่างประเทศอื่นที่ไม่ใช่ศัพท์เทคนิคภาษาอังกฤษปนเข้ามา (ใช้คำมาตรฐาน เช่น "ช่องโหว่", "อัปเดตความปลอดภัย", "ภัยคุกคามไซเบอร์", "ผู้ดูแลระบบ", "บุคลากร")
3. คงชื่อผลิตภัณฑ์ แบรนด์ องค์กร และคำศัพท์เทคนิคสากลเป็นภาษาอังกฤษตามต้นฉบับ ห้ามทับศัพท์ไทยแปลกๆ เช่น Gemini, ChatGPT, Copilot, Windows 11, Google Workspace, Google Chat, Google Docs, Chrome, Edge, LINE, Microsoft 365, Phishing, Malware, Ransomware, Zero-day, Passkey, 2FA, AI Agents
4. ความยาวของส่วน "เนื้อหาบทความ" ให้อยู่ในช่วง 400–500 คำ (ภาษาไทย)
5. ห้ามแต่งข้อมูลเพิ่มจากต้นฉบับโดยเด็ดขาด อ้างอิงเฉพาะข้อเท็จจริงที่มีในข้อมูลต้นฉบับด้านล่างเท่านั้น หากต้นฉบับไม่ระบุรายละเอียดใด ให้ละเว้น
6. จัดโครงสร้างด้วย Markdown ตามรูปแบบด้านล่างนี้เป๊ะๆ (ไม่ต้องใส่คำเกริ่นหรือข้อความนอกเหนือจากเทมเพลต):

## <หัวข้อบทความภาษาไทยที่สละสลวย ชัดเจน และตรงข้อเท็จจริง>

### คำอธิบายย่อ (Excerpt)
<สรุปใจความสำคัญ 2-3 ประโยค ด้วยภาษาไทยที่กระชับและน่าอ่าน>

### ข้อมูลสำหรับจัดทำภาพหน้าปก (Infographic / Banner)
- **ข้อความสั้นบนภาพหน้าปก:** <ข้อความสั้นกระชับ 1-2 บรรทัด อ่านแล้วเข้าใจประเด็นทันที>
- **คีย์เวิร์ดภาษาอังกฤษสำหรับค้นหารูปประกอบ:** `<keyword 1>`, `<keyword 2>`, `<keyword 3>`, `<keyword 4>`

### เนื้อหาบทความ
<เนื้อหาเต็มรูปแบบความยาว 400–500 คำ แบ่งเป็นหัวข้อย่อย (####) และรายการข้อ ๆ (- หรือ 1. 2. 3.) ให้อ่านง่าย>

### แหล่งที่มาต้นฉบับ
- [{candidate.title} — {candidate.source}]({candidate.url})

---
ข้อมูลข่าวต้นฉบับ:
- แหล่งข่าว: {candidate.source}
- วันที่เผยแพร่: {candidate.published}
- หัวข้อต้นฉบับ: {candidate.title}
- ลิงก์ต้นฉบับ: {candidate.url}
- เนื้อหาต้นฉบับ:
\"\"\"
{article_text}
\"\"\"
"""

    return llm.generate(
        prompt=prompt,
        system_instruction=system_instruction,
        temperature=0.25,
    )


def resolve_draft_path(now_bkk: datetime) -> Path:
    """Return drafts/YYYY-MM-DD.md (or drafts/YYYY-MM-DD-2.md if already present)."""
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    date_str = now_bkk.strftime("%Y-%m-%d")
    base_path = DRAFTS_DIR / f"{date_str}.md"
    if not base_path.exists():
        return base_path

    counter = 2
    while True:
        candidate_path = DRAFTS_DIR / f"{date_str}-{counter}.md"
        if not candidate_path.exists():
            return candidate_path
        counter += 1


def build_draft_document(now_bkk: datetime, article_sections: list[str]) -> str:
    """Assemble the final Markdown file containing 1-2 summarized articles."""
    date_str = now_bkk.strftime("%Y-%m-%d")
    time_str = now_bkk.strftime("%H:%M")
    header = (
        f"# คลังความรู้ทาง DIGITAL — ประจำวันที่ {date_str}\n\n"
        f"> จัดทำฉบับร่างอัตโนมัติเมื่อ {date_str} เวลา {time_str} น. (UTC+7) "
        f"| จำนวน {len(article_sections)} บทความ\n\n"
        "---\n\n"
    )
    body = "\n\n---\n\n".join(section.strip() for section in article_sections)
    return header + body + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch latest digital/IT news and generate Thai Markdown drafts via Gemini API."
    )
    parser.add_argument(
        "--max-articles",
        type=int,
        default=DEFAULT_MAX_ARTICLES,
        help="Number of articles to summarize (1 or 2). Defaults to MAX_ARTICLES env var or 2.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and score RSS candidates without calling Gemini API or modifying files.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    max_articles = max(1, min(2, args.max_articles))

    history_urls = load_history(HISTORY_FILE)
    seen_normalized = {normalize_url(u) for u in history_urls if normalize_url(u)}
    logger.info("Loaded %d URL(s) from %s", len(seen_normalized), HISTORY_FILE.name)

    candidates = fetch_rss_candidates(seen_normalized)
    if not candidates:
        logger.info("No new unseen articles found across RSS feeds. Exiting without changes.")
        return 0

    logger.info("Total unseen candidates collected: %d", len(candidates))

    if args.dry_run:
        logger.info("[DRY RUN] Top 5 scored candidates:")
        for i, c in enumerate(candidates[:5], start=1):
            logger.info(
                "  %d. [score=%d] (%s | %s) %s -> %s",
                i,
                c.relevance_score,
                c.source,
                c.published,
                c.title,
                c.url,
            )
        return 0

    try:
        llm = LLMClient(DEFAULT_LLM_PROVIDER)
    except RuntimeError as exc:
        logger.error("%s", exc)
        return 1

    selected = select_best_articles(llm, candidates, max_articles)
    if not selected:
        logger.info("No suitable articles selected. Exiting without changes.")
        return 0

    article_sections: list[str] = []
    processed_urls: list[str] = []

    for idx, candidate in enumerate(selected, start=1):
        logger.info(
            "Processing article %d/%d: [%s] %s",
            idx,
            len(selected),
            candidate.source,
            candidate.title,
        )
        article_text = fetch_article_text(candidate)
        if not article_text.strip():
            logger.warning("Skipping '%s' because no source text was available.", candidate.title)
            continue

        if idx > 1:
            time.sleep(2)

        markdown_section = summarize_article_thai(llm, candidate, article_text)
        article_sections.append(markdown_section)
        processed_urls.append(candidate.url)

    if not article_sections:
        logger.warning("No articles were successfully summarized. Nothing saved.")
        return 1

    now_bkk = datetime.now(tz=BANGKOK_TZ)
    draft_path = resolve_draft_path(now_bkk)
    document = build_draft_document(now_bkk, article_sections)
    draft_path.write_text(document, encoding="utf-8")
    logger.info("Saved draft to %s", draft_path.relative_to(BASE_DIR))

    updated_history = history_urls + processed_urls
    save_history(updated_history, HISTORY_FILE)
    logger.info("Updated %s with %d new URL(s).", HISTORY_FILE.name, len(processed_urls))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
