from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from app.browser import BrowserManager

logger = logging.getLogger(__name__)

WECHAT_ALLOWED_DOMAINS = (
    "mp.weixin.qq.com",
    "weixin.qq.com",
)

VERIFICATION_URL_PATTERNS = (
    "wappoc_appmsgcaptcha",
    "secitptpage/verify",
)

VERIFICATION_TEXT_MARKERS = (
    "环境异常",
    "完成验证后即可继续访问",
    "去验证",
)

DELETED_TEXT_MARKERS = (
    "该内容已被发布者删除",
    "此内容因违规无法查看",
    "此内容发送失败无法查看",
    "该公众号已被冻结",
)


@dataclass
class WeChatArticleData:
    title: str = ""
    author: str = ""
    account_name: str = ""
    publish_time: str = ""
    content_html: str = ""
    content_text: str = ""
    images: list[str] = field(default_factory=list)


@dataclass
class WeChatFetchResult:
    url: str
    final_url: str
    status: str  # "ok" | "blocked" | "unavailable"
    status_message: str | None
    page_title: str
    full_text: str
    raw_html: str | None
    article: WeChatArticleData
    elapsed_ms: int


def is_wechat_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return any(host == d or host.endswith(f".{d}") for d in WECHAT_ALLOWED_DOMAINS)


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value).strip()


def _extract_publish_time(soup: BeautifulSoup, raw_html: str) -> str:
    el = soup.select_one("#publish_time")
    if el:
        text = _clean_text(el.get_text())
        if text:
            return text

    # Fallback: WeChat embeds Unix timestamp in inline script (var ct = "1700000000";)
    match = re.search(r'\bvar\s+ct\s*=\s*["\'](\d{10})["\']', raw_html)
    if match:
        ts = int(match.group(1))
        dt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone()
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    return ""


def parse_wechat_html(
    raw_html: str,
    final_url: str,
    page_title: str = "",
    body_text: str = "",
) -> tuple[str, str | None, str, str, WeChatArticleData]:
    """Parse rendered WeChat HTML into full page text and structured article fields."""
    soup = BeautifulSoup(raw_html, "html.parser")

    resolved_page_title = _clean_text(page_title) or _clean_text(
        soup.title.get_text() if soup.title else ""
    )

    if body_text:
        full_text = body_text.strip()
    elif soup.body:
        full_text = soup.body.get_text("\n", strip=True)
    else:
        full_text = soup.get_text("\n", strip=True)

    # Extract structured fields
    title_el = soup.select_one("#activity-name")
    title = _clean_text(title_el.get_text() if title_el else "")
    if not title:
        og_title = soup.select_one('meta[property="og:title"]')
        if og_title and og_title.get("content"):
            title = _clean_text(str(og_title["content"]))
    if not title:
        title = resolved_page_title

    author_el = soup.select_one("#js_author_name")
    author = _clean_text(author_el.get_text() if author_el else "")
    if not author:
        meta_author = soup.select_one('meta[name="author"]')
        if meta_author and meta_author.get("content"):
            author = _clean_text(str(meta_author["content"]))

    account_el = soup.select_one("#js_name") or soup.select_one(".profile_nickname")
    account_name = _clean_text(account_el.get_text() if account_el else "")

    publish_time = _extract_publish_time(soup, raw_html)

    content_el = soup.select_one("#js_content")
    images: list[str] = []
    content_html = ""
    content_text = ""

    if content_el is not None:
        seen_imgs: set[str] = set()
        for img in content_el.find_all("img"):
            src = img.get("data-src") or img.get("src")
            if src:
                src_str = str(src).strip()
                img["src"] = src_str
                if src_str not in seen_imgs:
                    seen_imgs.add(src_str)
                    images.append(src_str)

        content_html = str(content_el)
        content_text = content_el.get_text("\n", strip=True)

    article = WeChatArticleData(
        title=title,
        author=author,
        account_name=account_name,
        publish_time=publish_time,
        content_html=content_html,
        content_text=content_text,
        images=images,
    )

    # Detect verification gate or deleted article when main content is absent
    status = "ok"
    status_message: str | None = None
    lower_url = final_url.lower()

    if content_el is None:
        if any(p in lower_url for p in VERIFICATION_URL_PATTERNS) or any(
            m in full_text for m in VERIFICATION_TEXT_MARKERS
        ):
            status = "blocked"
            status_message = "WeChat returned a human verification page."
        elif any(m in full_text for m in DELETED_TEXT_MARKERS):
            status = "unavailable"
            status_message = "The requested WeChat article is deleted or unavailable."

    return status, status_message, resolved_page_title, full_text, article


async def fetch_wechat_page(
    browser_manager: BrowserManager,
    url: str,
    *,
    timeout_ms: int = 30000,
    include_raw_html: bool = True,
    wait_selector: str | None = "#js_content",
) -> WeChatFetchResult:
    """Open a WeChat URL in CloakBrowser and return full page content and parsed fields."""
    started = time.perf_counter()

    async with browser_manager.new_page() as page:
        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)

        # Wait briefly for main WeChat content container if specified
        if wait_selector:
            selector_timeout = min(timeout_ms, 10000)
            try:
                await page.wait_for_selector(wait_selector, timeout=selector_timeout)
            except Exception:
                logger.debug(
                    "Selector %s not found within %dms for %s; continuing with full page capture",
                    wait_selector,
                    selector_timeout,
                    url,
                )

        # Gentle scroll to trigger lazy-loaded DOM elements
        try:
            await page.evaluate(
                """async () => {
                    const h = document.body ? document.body.scrollHeight : 0;
                    if (h > 0) {
                        window.scrollTo(0, Math.floor(h * 0.5));
                        await new Promise(r => setTimeout(r, 250));
                        window.scrollTo(0, h);
                        await new Promise(r => setTimeout(r, 250));
                    }
                }"""
            )
        except Exception:
            pass

        final_url = page.url
        page_title = await page.title()
        raw_html = await page.content()
        body_text = await page.evaluate(
            "() => (document.body ? document.body.innerText : '')"
        )

    status, status_message, resolved_title, full_text, article = parse_wechat_html(
        raw_html=raw_html,
        final_url=final_url,
        page_title=page_title,
        body_text=body_text,
    )

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return WeChatFetchResult(
        url=url,
        final_url=final_url,
        status=status,
        status_message=status_message,
        page_title=resolved_title,
        full_text=full_text,
        raw_html=raw_html if include_raw_html else None,
        article=article,
        elapsed_ms=elapsed_ms,
    )
