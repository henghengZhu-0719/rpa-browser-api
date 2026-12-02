from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status

from app.browser import BrowserManager
from app.config import settings
from app.providers.wechat import fetch_wechat_page, is_wechat_url
from app.schemas import (
    HealthResponse,
    WeChatArticleSchema,
    WeChatFetchRequest,
    WeChatFetchResponse,
)

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    manager = BrowserManager(settings)
    app.state.browser_manager = manager
    try:
        yield
    finally:
        await manager.close()


app = FastAPI(
    title="RPA Browser API",
    version="0.1.0",
    description="Open RPA API built on CloakBrowser. Currently provides WeChat page content extraction.",
    lifespan=lifespan,
)


def get_browser_manager(request: Request) -> BrowserManager:
    return request.app.state.browser_manager


def verify_api_key(
    x_api_key: Annotated[str | None, Header()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    expected = settings.api_key.strip()
    if not expected:
        return

    provided = x_api_key
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()

    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key.",
        )


async def _handle_wechat_fetch(
    payload: WeChatFetchRequest,
    manager: BrowserManager,
) -> WeChatFetchResponse:
    target_url = str(payload.url)
    if payload.strict_domain and not is_wechat_url(target_url):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="URL must belong to a WeChat domain (mp.weixin.qq.com / weixin.qq.com), or set strict_domain=false.",
        )

    try:
        result = await fetch_wechat_page(
            manager,
            target_url,
            timeout_ms=payload.timeout_ms,
            include_raw_html=payload.include_raw_html,
            wait_selector=payload.wait_selector,
        )
    except Exception as exc:
        logger.exception("Failed to fetch WeChat URL: %s", target_url)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch page: {exc}",
        ) from exc

    return WeChatFetchResponse(
        url=result.url,
        final_url=result.final_url,
        status=result.status,
        status_message=result.status_message,
        page_title=result.page_title,
        full_text=result.full_text,
        raw_html=result.raw_html,
        article=WeChatArticleSchema(
            title=result.article.title,
            author=result.article.author,
            account_name=result.article.account_name,
            publish_time=result.article.publish_time,
            content_html=result.article.content_html,
            content_text=result.article.content_text,
            images=result.article.images,
        ),
        elapsed_ms=result.elapsed_ms,
    )


@app.get("/health", response_model=HealthResponse, tags=["system"])
async def health(
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> HealthResponse:
    return HealthResponse(
        status="ok",
        browser_connected=manager.is_connected,
        active_requests=manager.active_requests,
        total_requests=manager.total_requests,
        max_concurrency=settings.max_concurrency,
    )


@app.post(
    "/api/v1/wechat/fetch",
    response_model=WeChatFetchResponse,
    dependencies=[Depends(verify_api_key)],
    tags=["wechat"],
)
async def fetch_wechat_post(
    payload: WeChatFetchRequest,
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> WeChatFetchResponse:
    return await _handle_wechat_fetch(payload, manager)


@app.get(
    "/api/v1/wechat/fetch",
    response_model=WeChatFetchResponse,
    dependencies=[Depends(verify_api_key)],
    tags=["wechat"],
)
async def fetch_wechat_get(
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
    url: str = Query(..., description="Target WeChat article URL"),
    include_raw_html: bool = Query(default=True),
    strict_domain: bool = Query(default=True),
    wait_selector: str | None = Query(default="#js_content"),
    timeout_ms: int = Query(default=30000, ge=3000, le=120000),
) -> WeChatFetchResponse:
    payload = WeChatFetchRequest(
        url=url,  # type: ignore[arg-type]
        include_raw_html=include_raw_html,
        strict_domain=strict_domain,
        wait_selector=wait_selector,
        timeout_ms=timeout_ms,
    )
    return await _handle_wechat_fetch(payload, manager)
