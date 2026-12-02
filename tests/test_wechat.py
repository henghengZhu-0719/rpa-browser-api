from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi.testclient import TestClient

from app.main import app, get_browser_manager
from app.providers.wechat import is_wechat_url, parse_wechat_html

SAMPLE_WECHAT_HTML = """<!DOCTYPE html>
<html>
<head>
  <title>测试微信文章</title>
  <meta property="og:title" content="OG测试标题" />
</head>
<body>
  <h1 id="activity-name">  测试公众号文章标题  </h1>
  <span id="js_author_name">张三</span>
  <a id="js_name">测试公众号</a>
  <em id="publish_time">2026-12-02 10:00</em>
  <div id="js_content">
    <p>第一段正文内容。</p>
    <img data-src="https://mmbiz.qpic.cn/img1.png" />
    <p>第二段正文内容。</p>
    <img src="https://mmbiz.qpic.cn/img2.png" />
  </div>
</body>
</html>
"""

SAMPLE_BLOCKED_HTML = """<!DOCTYPE html>
<html>
<head><title>验证</title></head>
<body><div>当前环境异常，完成验证后即可继续访问</div></body>
</html>
"""


class FakePage:
    def __init__(self, html: str, url: str, title: str = "测试微信文章") -> None:
        self._html = html
        self.url = url
        self._title = title

    async def goto(self, url: str, **kwargs: Any) -> None:
        self.url = url

    async def wait_for_selector(self, selector: str, **kwargs: Any) -> None:
        return None

    async def evaluate(self, script: str) -> Any:
        if "innerText" in script:
            return "测试公众号文章标题\n第一段正文内容。\n第二段正文内容。"
        return None

    async def title(self) -> str:
        return self._title

    async def content(self) -> str:
        return self._html


class FakeBrowserManager:
    def __init__(self, html: str = SAMPLE_WECHAT_HTML) -> None:
        self._html = html
        self.is_connected = True
        self.active_requests = 0
        self.total_requests = 1

    @asynccontextmanager
    async def new_page(self, **kwargs: Any):
        yield FakePage(self._html, "https://mp.weixin.qq.com/s/test123")


def test_is_wechat_url() -> None:
    assert is_wechat_url("https://mp.weixin.qq.com/s/abc123")
    assert is_wechat_url("https://weixin.qq.com/r/xyz")
    assert not is_wechat_url("https://example.com/article")


def test_parse_wechat_html_article() -> None:
    status, msg, page_title, full_text, article = parse_wechat_html(
        raw_html=SAMPLE_WECHAT_HTML,
        final_url="https://mp.weixin.qq.com/s/test123",
    )
    assert status == "ok"
    assert msg is None
    assert page_title == "测试微信文章"
    assert "第一段正文内容" in full_text
    assert article.title == "测试公众号文章标题"
    assert article.author == "张三"
    assert article.account_name == "测试公众号"
    assert article.publish_time == "2026-12-02 10:00"
    assert "第一段正文内容。" in article.content_text
    assert article.images == [
        "https://mmbiz.qpic.cn/img1.png",
        "https://mmbiz.qpic.cn/img2.png",
    ]
    assert 'src="https://mmbiz.qpic.cn/img1.png"' in article.content_html


def test_parse_wechat_html_blocked() -> None:
    status, msg, _, _, _ = parse_wechat_html(
        raw_html=SAMPLE_BLOCKED_HTML,
        final_url="https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha",
    )
    assert status == "blocked"
    assert msg is not None


def test_health_and_fetch_endpoints() -> None:
    fake_manager = FakeBrowserManager()
    app.dependency_overrides[get_browser_manager] = lambda: fake_manager
    try:
        with TestClient(app) as client:
            health_resp = client.get("/health")
            assert health_resp.status_code == 200
            assert health_resp.json()["status"] == "ok"

            post_resp = client.post(
                "/api/v1/wechat/fetch",
                json={"url": "https://mp.weixin.qq.com/s/test123"},
            )
            assert post_resp.status_code == 200
            data = post_resp.json()
            assert data["status"] == "ok"
            assert data["article"]["title"] == "测试公众号文章标题"
            assert data["raw_html"] is not None
            assert "第一段正文内容" in data["full_text"]

            # Strict domain rejects non-wechat URLs
            bad_resp = client.post(
                "/api/v1/wechat/fetch",
                json={"url": "https://example.com/not-wechat"},
            )
            assert bad_resp.status_code == 422

            # GET endpoint also works
            get_resp = client.get(
                "/api/v1/wechat/fetch",
                params={"url": "https://mp.weixin.qq.com/s/test123", "include_raw_html": "false"},
            )
            assert get_resp.status_code == 200
            assert get_resp.json()["raw_html"] is None
    finally:
        app.dependency_overrides.clear()
