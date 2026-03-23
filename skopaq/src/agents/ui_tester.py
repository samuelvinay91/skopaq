"""UI Tester Agent — executes browser-based UI tests via Playwright.

This agent:
- Connects to Selenium Grid via CDP when ``SELENIUM_URL`` is set, so tests
  are visible in noVNC at port 7900 while using Playwright's full selector engine.
- Falls back to a local headless Chromium via ``playwright.async_api``
- Executes test steps (goto, click, fill, type, select, hover, wait, etc.)
- Validates assertions (url_contains, element_visible, text_contains, etc.)
- Tracks per-step pass/fail counts
- Captures a final screenshot
"""

from __future__ import annotations

import asyncio
import time

import httpx
import structlog
from playwright.async_api import async_playwright

from src.agents.base import BaseAgent
from src.core.config import get_settings
from src.storage.models import TestAssertion, TestResult, TestSpec, TestStatus, TestStep

logger = structlog.get_logger()


class UITesterAgent(BaseAgent):
    """Agent that executes UI test specifications against a live web app.

    When ``SELENIUM_URL`` is configured, tests run via Playwright connected
    to the Selenium Grid browser through CDP — visible live through noVNC
    at port 7900, with full Playwright selector support (:has-text(), etc.).
    Otherwise falls back to local headless Playwright.
    """

    # ------------------------------------------------------------------
    # BaseAgent interface
    # ------------------------------------------------------------------

    def _get_system_prompt(self) -> str:
        return (
            "You are an expert UI tester. When asked to verify a screenshot:\n"
            "1. Look for the specific elements mentioned\n"
            "2. Check if text, buttons, forms are visible and correct\n"
            "3. Identify any error messages or unexpected states\n"
            "4. Report exactly what you observe\n"
        )

    # Max concurrent browser sessions (matches SE_NODE_MAX_SESSIONS)
    MAX_PARALLEL = 4

    async def execute(self, state: dict) -> dict:
        """Execute UI tests found in *state* — up to MAX_PARALLEL concurrently."""
        specs: list[TestSpec | dict] = state.get("test_specs") or []

        auth_data = state.get("auth_config")
        storage_state = None
        if isinstance(auth_data, dict):
            storage_state = auth_data.get("storage_state")

        parsed: list[TestSpec] = []
        for spec_data in specs:
            if isinstance(spec_data, dict):
                parsed.append(TestSpec.from_dict(spec_data))
            else:
                parsed.append(spec_data)

        # Run tests in parallel batches
        semaphore = asyncio.Semaphore(self.MAX_PARALLEL)

        async def _run_one(spec: TestSpec) -> TestResult:
            async with semaphore:
                return await self.run_test(spec, storage_state=storage_state)

        results = await asyncio.gather(*[_run_one(s) for s in parsed])

        state["test_results"] = list(results)
        return state

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run_test(
        self,
        spec: TestSpec,
        *,
        storage_state: dict | None = None,
    ) -> TestResult:
        """Run a single UI test via Playwright (Grid CDP or local headless)."""
        selenium_url = get_settings().selenium_url
        if selenium_url:
            return await self._run_test_grid(spec, selenium_url, storage_state=storage_state)
        return await self._run_test_playwright(spec, storage_state=storage_state)

    # ------------------------------------------------------------------
    # Grid CDP path (Playwright via Selenium Grid — visible in noVNC)
    # ------------------------------------------------------------------

    async def _run_test_grid(
        self, spec: TestSpec, selenium_url: str, *, storage_state: dict | None = None,
    ) -> TestResult:
        """Execute a test via Playwright connected to Selenium Grid's browser through CDP."""
        self.logger.info("Running UI test (Grid CDP)", test_id=spec.id, test_name=spec.name)

        start = time.monotonic()
        steps_passed = 0
        steps_failed = 0
        error_message: str | None = None
        screenshot: bytes | None = None
        session_id: str | None = None

        # Grid base URL (strip /wd/hub suffix if present)
        grid_base = selenium_url.rstrip("/")
        if grid_base.endswith("/wd/hub"):
            grid_base = grid_base[: -len("/wd/hub")]

        try:
            # 1. Create a WebDriver session on the Grid (starts Chrome on X11 display)
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    f"{grid_base}/wd/hub/session",
                    json={
                        "capabilities": {
                            "alwaysMatch": {
                                "browserName": "chrome",
                                "goog:chromeOptions": {
                                    "args": ["--window-size=1920,1080"],
                                },
                            }
                        }
                    },
                )
                resp.raise_for_status()
                session_data = resp.json()
                session_id = session_data["value"]["sessionId"]

            self.logger.info(
                "grid_session_created",
                session_id=session_id[:12],
                grid=grid_base,
            )

            # 2. Connect Playwright via Grid's CDP proxy
            cdp_url = f"ws://{grid_base.split('//')[1]}/session/{session_id}/se/cdp"

            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(cdp_url)
                contexts = browser.contexts
                if contexts:
                    context = contexts[0]
                else:
                    context = await browser.new_context(
                        viewport={"width": 1920, "height": 1080}
                    )
                    if storage_state:
                        await context.add_cookies(storage_state.get("cookies", []))

                pages = context.pages
                page = pages[0] if pages else await context.new_page()

                try:
                    for step in spec.steps:
                        try:
                            await self._execute_step(page, step)
                            steps_passed += 1
                        except Exception as exc:
                            steps_failed += 1
                            error_message = f"Step '{step.action}' failed: {exc}"
                            self.logger.warning(
                                "step_failed",
                                action=step.action,
                                target=step.target,
                                error=str(exc),
                            )
                            break

                    if error_message is None:
                        for assertion in spec.assertions:
                            try:
                                await self._check_assertion(page, assertion)
                            except AssertionError as exc:
                                steps_failed += 1
                                error_message = str(exc)
                                self.logger.warning(
                                    "assertion_failed",
                                    assertion_type=assertion.type,
                                    error=str(exc),
                                )
                                break

                    try:
                        screenshot = await page.screenshot()
                    except Exception:
                        pass

                except Exception as exc:
                    error_message = f"Unexpected error: {exc}"
                    self.logger.error("ui_test_error", error=str(exc))
                finally:
                    # Disconnect Playwright (does NOT close the browser)
                    await browser.close()

        except Exception as exc:
            if not error_message:
                error_message = f"Grid connection error: {exc}"
                self.logger.error("grid_cdp_error", error=str(exc))
        finally:
            # 3. Clean up the WebDriver session (closes Chrome on Grid)
            if session_id:
                try:
                    async with httpx.AsyncClient(timeout=10) as client:
                        await client.delete(
                            f"{grid_base}/wd/hub/session/{session_id}"
                        )
                except Exception:
                    pass

        duration = time.monotonic() - start
        status = TestStatus.PASSED if error_message is None else TestStatus.FAILED

        if status == TestStatus.FAILED and error_message:
            await self._send_to_agent(
                to_agent="SelfHealerAgent",
                topic="test_failed",
                payload={
                    "test_id": spec.id,
                    "test_name": spec.name,
                    "error_message": error_message,
                    "steps_passed": steps_passed,
                    "steps_failed": steps_failed,
                },
            )

        self.logger.info(
            "UI test complete",
            test_id=spec.id,
            status=str(status),
            steps_passed=steps_passed,
            steps_failed=steps_failed,
            duration=f"{duration:.2f}s",
        )

        return TestResult(
            test_id=spec.id,
            status=status,
            duration_seconds=round(duration, 3),
            error_message=error_message,
            screenshot=screenshot,
            steps_passed=steps_passed,
            steps_failed=steps_failed,
        )

    # ------------------------------------------------------------------
    # Local Playwright path (headless fallback)
    # ------------------------------------------------------------------

    async def _run_test_playwright(
        self, spec: TestSpec, *, storage_state: dict | None = None,
    ) -> TestResult:
        """Execute a test via local headless Playwright."""
        self.logger.info("Running UI test", test_id=spec.id, test_name=spec.name)

        start = time.monotonic()
        steps_passed = 0
        steps_failed = 0
        error_message: str | None = None
        screenshot: bytes | None = None

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context_kwargs: dict = {"viewport": {"width": 1920, "height": 1080}}
            if storage_state:
                context_kwargs["storage_state"] = storage_state
            context = await browser.new_context(**context_kwargs)
            page = await context.new_page()

            try:
                for step in spec.steps:
                    try:
                        await self._execute_step(page, step)
                        steps_passed += 1
                    except Exception as exc:
                        steps_failed += 1
                        error_message = f"Step '{step.action}' failed: {exc}"
                        self.logger.warning("step_failed", action=step.action,
                                            target=step.target, error=str(exc))
                        break

                if error_message is None:
                    for assertion in spec.assertions:
                        try:
                            await self._check_assertion(page, assertion)
                        except AssertionError as exc:
                            steps_failed += 1
                            error_message = str(exc)
                            self.logger.warning("assertion_failed",
                                                assertion_type=assertion.type,
                                                error=str(exc))
                            break

                try:
                    screenshot = await page.screenshot()
                except Exception:
                    pass

            except Exception as exc:
                error_message = f"Unexpected error: {exc}"
                self.logger.error("ui_test_error", error=str(exc))
            finally:
                await browser.close()

        duration = time.monotonic() - start
        status = TestStatus.PASSED if error_message is None else TestStatus.FAILED

        if status == TestStatus.FAILED and error_message:
            await self._send_to_agent(
                to_agent="SelfHealerAgent", topic="test_failed",
                payload={"test_id": spec.id, "test_name": spec.name,
                         "error_message": error_message,
                         "steps_passed": steps_passed, "steps_failed": steps_failed},
            )

        self.logger.info("UI test complete", test_id=spec.id, status=str(status),
                         steps_passed=steps_passed, steps_failed=steps_failed,
                         duration=f"{duration:.2f}s")

        return TestResult(test_id=spec.id, status=status,
                          duration_seconds=round(duration, 3),
                          error_message=error_message, screenshot=screenshot,
                          steps_passed=steps_passed, steps_failed=steps_failed)

    # ------------------------------------------------------------------
    # Playwright step/assertion helpers (shared by both paths)
    # ------------------------------------------------------------------

    async def _execute_step(self, page, step: TestStep) -> None:
        """Execute a single test step on the Playwright page."""
        action = step.action.lower()
        target = step.target
        value = step.value
        timeout = step.timeout

        if action == "goto":
            await page.goto(target, timeout=timeout)
        elif action == "click":
            await page.click(target, timeout=timeout)
        elif action == "fill":
            await page.fill(target, value or "", timeout=timeout)
        elif action == "type":
            await page.type(target, value or "", timeout=timeout)
        elif action == "select":
            await page.select_option(target, value or "", timeout=timeout)
        elif action == "hover":
            await page.hover(target, timeout=timeout)
        elif action == "wait":
            # Numeric target = sleep duration in milliseconds
            try:
                ms = int(target)
                await page.wait_for_timeout(ms)
            except (ValueError, TypeError):
                await page.wait_for_selector(target, timeout=timeout)
        elif action in ("press_key", "press"):
            key = value or target
            if action == "press" and target and value:
                # "press" with target+value: press key on specific element
                await page.press(target, value, timeout=timeout)
            else:
                await page.keyboard.press(key)
        elif action == "screenshot":
            await page.screenshot()
        elif action == "scroll":
            direction = value or "down"
            if direction == "down":
                await page.evaluate("window.scrollBy(0, 500)")
            elif direction == "up":
                await page.evaluate("window.scrollBy(0, -500)")
            elif direction == "bottom":
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            elif direction == "top":
                await page.evaluate("window.scrollTo(0, 0)")
            else:
                try:
                    px = int(direction)
                except (ValueError, TypeError):
                    px = 300
                await page.evaluate(f"window.scrollBy(0, {px})")
        elif action in ("double_click", "dblclick"):
            await page.dblclick(target, timeout=timeout)
        elif action == "check":
            await page.check(target, timeout=timeout)
        elif action == "uncheck":
            await page.uncheck(target, timeout=timeout)
        elif action == "reload":
            await page.reload(timeout=timeout)
        elif action == "clear":
            await page.fill(target, "", timeout=timeout)
        else:
            raise ValueError(f"Unknown step action: {action}")

    async def _check_assertion(self, page, assertion: TestAssertion) -> None:
        """Evaluate a single assertion against the current page state."""
        atype = assertion.type.lower()
        target = assertion.target
        expected = assertion.expected or ""

        if atype == "url_contains":
            current_url = page.url
            if expected not in current_url:
                raise AssertionError(f"URL assertion failed: expected '{expected}' in '{current_url}'")
        elif atype == "element_visible":
            selector = target or expected
            visible = await page.is_visible(selector)
            if not visible:
                raise AssertionError(f"Element not visible: '{selector}'")
        elif atype == "element_hidden":
            selector = target or expected
            visible = await page.is_visible(selector)
            if visible:
                raise AssertionError(f"Element should be hidden but is visible: '{selector}'")
        elif atype == "text_contains":
            text = await page.inner_text(target or "body")
            if expected not in text:
                raise AssertionError(f"Text assertion failed: expected '{expected}' in element '{target}'")
        elif atype == "text_equals":
            text = await page.inner_text(target or "body")
            if text.strip() != expected.strip():
                raise AssertionError(f"Text equality failed: expected '{expected}', got '{text.strip()}'")
        elif atype == "title_contains":
            title = await page.title()
            if expected not in title:
                raise AssertionError(f"Title assertion failed: expected '{expected}' in '{title}'")
        else:
            self.logger.warning("Unknown assertion type", assertion_type=atype)
