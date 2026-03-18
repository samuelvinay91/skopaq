"""AuthExecutor — handle login during exploration."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

try:
    import structlog
    logger = structlog.get_logger()
except ImportError:
    import logging
    logger = logging.getLogger(__name__)


@dataclass
class AuthExecutor:
    """Handles authentication during deep exploration."""

    username: str | None = None
    password: str | None = None
    login_url: str | None = None
    authenticated: bool = False
    _cookies: list[dict] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> AuthExecutor:
        return cls(
            username=os.environ.get("SKOPAQ_USER"),
            password=os.environ.get("SKOPAQ_PASS"),
        )

    @property
    def has_credentials(self) -> bool:
        return bool(self.username and self.password)

    async def detect_login_form(self, page) -> bool:
        """Check whether the current page contains a login form."""
        password_input = await page.query_selector('input[type="password"]')
        return password_input is not None

    async def execute_login(self, page, *, login_url: str | None = None) -> bool:
        """Fill in credentials and submit the login form.

        Args:
            page: Playwright page object.
            login_url: Optional URL to navigate to before filling the form.

        Returns:
            True if login succeeded, False otherwise.
        """
        if not self.has_credentials:
            logger.warning("auth_no_credentials")
            return False

        url = login_url or self.login_url
        if url:
            await page.goto(url, wait_until="domcontentloaded")

        try:
            # --- username / email field ---
            username_selectors = [
                'input[type="email"]',
                'input[name="email"]',
                'input[name="username"]',
                'input[id="email"]',
                'input[id="username"]',
                'input[type="text"]',
            ]
            for sel in username_selectors:
                el = await page.query_selector(sel)
                if el:
                    await el.fill(self.username)
                    break

            # --- password field ---
            password_el = await page.query_selector('input[type="password"]')
            if password_el:
                await password_el.fill(self.password)

            # --- submit ---
            submit_selectors = [
                'button[type="submit"]',
                'input[type="submit"]',
                'button:has-text("Log in")',
                'button:has-text("Sign in")',
            ]
            for sel in submit_selectors:
                el = await page.query_selector(sel)
                if el:
                    await el.click()
                    break

            await page.wait_for_load_state("networkidle", timeout=10000)

            # If a password field is still visible, login likely failed.
            has_password = await page.query_selector('input[type="password"]')
            if has_password:
                logger.warning("auth_login_failed", url=url)
                return False

            self._cookies = await page.context.cookies()
            self.authenticated = True
            self.login_url = url
            logger.info("auth_login_success", url=url)
            return True

        except Exception as exc:
            logger.error("auth_login_error", error=str(exc))
            return False

    async def apply_cookies(self, context) -> None:
        """Restore saved cookies to a browser context."""
        if self._cookies:
            await context.add_cookies(self._cookies)

    @property
    def cookies(self) -> list[dict]:
        """Return a copy of saved cookies."""
        return list(self._cookies)
