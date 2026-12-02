from __future__ import annotations

from pydantic import BaseModel, Field, HttpUrl


class WeChatFetchRequest(BaseModel):
    url: HttpUrl = Field(..., description="Target WeChat article URL (e.g. https://mp.weixin.qq.com/s/...)")
    include_raw_html: bool = Field(
        default=True,
        description="Whether to include the complete rendered page HTML in the response.",
    )
    strict_domain: bool = Field(
        default=True,
        description="Only allow WeChat domains (mp.weixin.qq.com / weixin.qq.com) when true.",
    )
    wait_selector: str | None = Field(
        default="#js_content",
        description="CSS selector to wait for before capturing page content.",
    )
    timeout_ms: int = Field(
        default=30000,
        ge=3000,
        le=120000,
        description="Navigation timeout in milliseconds.",
    )


class WeChatArticleSchema(BaseModel):
    title: str = ""
    author: str = ""
    account_name: str = ""
    publish_time: str = ""
    content_html: str = ""
    content_text: str = ""
    images: list[str] = Field(default_factory=list)


class WeChatFetchResponse(BaseModel):
    url: str
    final_url: str
    status: str = Field(..., description="ok | blocked | unavailable")
    status_message: str | None = None
    page_title: str = ""
    full_text: str = Field(..., description="Full visible text of the rendered page.")
    raw_html: str | None = Field(
        default=None,
        description="Full rendered HTML of the page (when include_raw_html=true).",
    )
    article: WeChatArticleSchema
    elapsed_ms: int


class HealthResponse(BaseModel):
    status: str
    browser_connected: bool
    active_requests: int
    total_requests: int
    max_concurrency: int
