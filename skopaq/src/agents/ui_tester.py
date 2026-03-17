"""UI Tester Agent — executes browser-based UI tests via Playwright.

This agent:
- Launches a headless Chromium browser via ``playwright.async_api``
- Executes test steps (goto, click, fill, type, select, hover, wait, etc.)
- Validates assertions (url_contains, element_visible, text_contains, etc.)
- Tracks per-step pass/fail counts
- Captures a final screenshot
"""

from __future__ import annotations

import time

from playwright.async_api import async_playwright

from src.agents.base import BaseAgent
from src.storage.models import TestAssertion, TestResult, TestSpec, TestStatus, TestStep


class UITesterAgent(BaseAgent):
    """Agent that executes UI test specifications against a live web app.

    Usage::

        agent = UITesterAgent()
        spec = TestSpec(
            name="Login flow",
            steps=[
                TestStep(action="goto", target="http://localhost:3000/login"),
                TestStep(action="fill", target="#email", value="user@example.com"),
                TestStep(action="fill", target="#password", value="secret"),
                TestStep(action="click", target="button[type=submit]"),
            ],
            assertions=[
                TestAssertion(type="url_contains", expected="/dashboard"),
                TestAssertion(type="element_visible", target="text=Welcome"),
            ],
        )
        result = await agent.run_test(spec)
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

    async def execute(self, state: dict) -> dict:
        """Execute UI tests found in *state*.

        Expected state keys:
            ``test_specs``: list of ``TestSpec`` (or dicts) to run.
            ``app_url``: base URL (unused if steps contain absolute URLs).

        Updated state keys:
            ``test_results``: list of ``TestResult`` objects.
        """
        specs: list[TestSpec | dict] = state.get("test_specs", [])

        results: list[TestResult] = []
        for spec_data in specs:
            if isinstance(spec_data, dict):
                spec = TestSpec.from_dict(spec_data)
            else:
                spec = spec_data
            result = await self.run_test(spec)
            results.append(result)

        state["test_results"] = results
        return state

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run_test(self, spec: TestSpec) -> TestResult:
        """Run a single UI test specification and return the result.

        Launches a headless Chromium browser, executes each step, then
        checks each assertion.  Returns a :class:`TestResult`.
        """
        self.logger.info("Running UI test", test_id=spec.id, test_name=spec.name)

        start = time.monotonic()
        steps_passed = 0
        steps_failed = 0
        error_message: str | None = None
        screenshot: bytes | None = None

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context(
                viewport={"width": 1920, "height": 1080},
            )
            page = await context.new_page()

            try:
                # Execute steps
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

                # Check assertions (only if all steps passed)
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

                # Capture final screenshot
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

        # If a test failed, notify the SelfHealer via the agent bus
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
    # Internal: step execution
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
            await page.wait_for_selector(target, timeout=timeout)

        elif action == "press_key":
            key = value or target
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
                await page.evaluate(
                    "window.scrollTo(0, document.body.scrollHeight)"
                )
            elif direction == "top":
                await page.evaluate("window.scrollTo(0, 0)")
            else:
                await page.evaluate(f"window.scrollBy(0, {direction})")

        elif action == "double_click":
            await page.dblclick(target, timeout=timeout)

        else:
            raise ValueError(f"Unknown step action: {action}")

    # ------------------------------------------------------------------
    # Internal: assertion checking
    # ------------------------------------------------------------------

    async def _check_assertion(self, page, assertion: TestAssertion) -> None:
        """Evaluate a single assertion against the current page state.

        Raises :class:`AssertionError` on failure.
        """
        atype = assertion.type.lower()
        target = assertion.target
        expected = assertion.expected or ""

        if atype == "url_contains":
            current_url = page.url
            if expected not in current_url:
                raise AssertionError(
                    f"URL assertion failed: expected '{expected}' in '{current_url}'"
                )

        elif atype == "element_visible":
            selector = target or expected
            visible = await page.is_visible(selector)
            if not visible:
                raise AssertionError(
                    f"Element not visible: '{selector}'"
                )

        elif atype == "element_hidden":
            selector = target or expected
            visible = await page.is_visible(selector)
            if visible:
                raise AssertionError(
                    f"Element should be hidden but is visible: '{selector}'"
                )

        elif atype == "text_contains":
            text = await page.inner_text(target or "body")
            if expected not in text:
                raise AssertionError(
                    f"Text assertion failed: expected '{expected}' in element '{target}'"
                )

        elif atype == "text_equals":
            text = await page.inner_text(target or "body")
            if text.strip() != expected.strip():
                raise AssertionError(
                    f"Text equality failed: expected '{expected}', got '{text.strip()}'"
                )

        elif atype == "title_contains":
            title = await page.title()
            if expected not in title:
                raise AssertionError(
                    f"Title assertion failed: expected '{expected}' in '{title}'"
                )

        else:
            self.logger.warning("Unknown assertion type", assertion_type=atype)
