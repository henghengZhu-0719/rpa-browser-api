from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from app.config import Settings

logger = logging.getLogger(__name__)


class BrowserManager:
    """Manages a shared CloakBrowser instance with bounded concurrency and auto-recovery."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._browser: Any = None
        self._lifecycle_lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max(1, settings.max_concurrency))
        self._active_requests = 0
        self._requests_since_launch = 0
        self._total_requests = 0

    @property
    def is_connected(self) -> bool:
        if self._browser is None:
            return False
        try:
            return bool(self._browser.is_connected())
        except Exception:
            return False

    @property
    def active_requests(self) -> int:
        return self._active_requests

    @property
    def total_requests(self) -> int:
        return self._total_requests

    async def start(self) -> None:
        async with self._lifecycle_lock:
            await self._ensure_browser_locked()

    async def close(self) -> None:
        async with self._lifecycle_lock:
            await self._close_browser_locked()

    async def _ensure_browser_locked(self) -> Any:
        if self.is_connected:
            return self._browser

        if self._browser is not None:
            await self._close_browser_locked()

        from cloakbrowser import launch_async

        if self._settings.cloakbrowser_license_key:
            os.environ["CLOAKBROWSER_LICENSE_KEY"] = self._settings.cloakbrowser_license_key

        launch_kwargs: dict[str, Any] = {
            "headless": self._settings.headless,
            "humanize": self._settings.humanize,
        }
        if self._settings.proxy_url:
            launch_kwargs["proxy"] = self._settings.proxy_url
            if self._settings.geoip:
                launch_kwargs["geoip"] = True

        logger.info(
            "Launching CloakBrowser (headless=%s, humanize=%s, proxy=%s)",
            self._settings.headless,
            self._settings.humanize,
            bool(self._settings.proxy_url),
        )
        self._browser = await launch_async(**launch_kwargs)
        self._requests_since_launch = 0
        return self._browser

    async def _close_browser_locked(self) -> None:
        browser = self._browser
        self._browser = None
        if browser is not None:
            try:
                await browser.close()
            except Exception as exc:
                logger.warning("Error closing CloakBrowser: %s", exc)

    async def _maybe_recycle_browser(self) -> None:
        if self._settings.max_requests_per_browser <= 0:
            return
        if self._requests_since_launch < self._settings.max_requests_per_browser:
            return
        if self._active_requests > 0:
            return

        async with self._lifecycle_lock:
            if (
                self._active_requests == 0
                and self._requests_since_launch >= self._settings.max_requests_per_browser
            ):
                logger.info(
                    "Recycling CloakBrowser after %d requests to reclaim memory",
                    self._requests_since_launch,
                )
                await self._close_browser_locked()

    @asynccontextmanager
    async def new_page(
        self,
        *,
        locale: str = "zh-CN",
        timezone_id: str = "Asia/Shanghai",
        viewport: dict[str, int] | None = None,
    ) -> AsyncIterator[Any]:
        async with self._semaphore:
            async with self._lifecycle_lock:
                browser = await self._ensure_browser_locked()
                self._active_requests += 1
                self._requests_since_launch += 1
                self._total_requests += 1

            context = None
            page = None
            try:
                context_kwargs: dict[str, Any] = {
                    "locale": locale,
                    "timezone_id": timezone_id,
                    "viewport": viewport or {"width": 1366, "height": 900},
                }
                context = await browser.new_context(**context_kwargs)
                page = await context.new_page()
                yield page
            finally:
                if page is not None:
                    try:
                        await page.close()
                    except Exception:
                        pass
                if context is not None:
                    try:
                        await context.close()
                    except Exception:
                        pass

                async with self._lifecycle_lock:
                    self._active_requests = max(0, self._active_requests - 1)

                await self._maybe_recycle_browser()
