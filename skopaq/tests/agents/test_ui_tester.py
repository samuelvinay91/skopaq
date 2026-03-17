"""Tests for UITesterAgent — Playwright-based browser test execution."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.ui_tester import UITesterAgent
from src.storage.models import TestAssertion, TestResult, TestSpec, TestStatus, TestStep


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_agent() -> UITesterAgent:
    """Create a UITesterAgent with mocked settings."""
    with patch("src.core.config.get_settings") as mock_settings:
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0
        return UITesterAgent()


def _make_page_mock(
    *,
    url: str = "http://localhost:3000/dashboard",
    title: str = "Dashboard",
    is_visible: bool = True,
    inner_text: str = "Welcome back, Ada",
    screenshot: bytes = b"fake-screenshot-data",
) -> AsyncMock:
    """Build a Playwright page mock with sensible defaults."""
    page = AsyncMock()
    page.url = url
    page.title = AsyncMock(return_value=title)
    page.is_visible = AsyncMock(return_value=is_visible)
    page.inner_text = AsyncMock(return_value=inner_text)
    page.screenshot = AsyncMock(return_value=screenshot)
    page.goto = AsyncMock()
    page.click = AsyncMock()
    page.fill = AsyncMock()
    page.type = AsyncMock()
    page.select_option = AsyncMock()
    page.hover = AsyncMock()
    page.wait_for_selector = AsyncMock()
    page.dblclick = AsyncMock()
    page.evaluate = AsyncMock()
    page.keyboard = MagicMock()
    page.keyboard.press = AsyncMock()
    return page


def _make_playwright_mock(page: AsyncMock) -> AsyncMock:
    """Build the full async_playwright context manager chain.

    Returns a mock that can be used with ``async with async_playwright() as pw:``.
    """
    mock_context = AsyncMock()
    mock_context.new_page = AsyncMock(return_value=page)

    mock_browser = AsyncMock()
    mock_browser.new_context = AsyncMock(return_value=mock_context)
    mock_browser.close = AsyncMock()

    mock_chromium = AsyncMock()
    mock_chromium.launch = AsyncMock(return_value=mock_browser)

    mock_pw = MagicMock()
    mock_pw.chromium = mock_chromium

    # async_playwright() returns an async context manager
    pw_cm = AsyncMock()
    pw_cm.__aenter__ = AsyncMock(return_value=mock_pw)
    pw_cm.__aexit__ = AsyncMock(return_value=False)

    return pw_cm


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_execute_passing_test():
    """All steps succeed and assertions pass -> PASSED."""
    agent = _make_agent()

    spec = TestSpec(
        name="Login and verify dashboard",
        steps=[
            TestStep(action="goto", target="http://localhost:3000/login"),
            TestStep(action="fill", target="#email", value="user@example.com"),
            TestStep(action="fill", target="#password", value="secret"),
            TestStep(action="click", target="button[type=submit]"),
        ],
        assertions=[
            TestAssertion(type="url_contains", expected="/dashboard"),
            TestAssertion(type="element_visible", target=".welcome-banner"),
        ],
    )

    page = _make_page_mock()
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        result = await agent.run_test(spec)

    assert isinstance(result, TestResult)
    assert result.status == TestStatus.PASSED
    assert result.error_message is None
    assert result.steps_passed == 4
    assert result.steps_failed == 0
    assert result.screenshot == b"fake-screenshot-data"

    # Verify Playwright calls
    page.goto.assert_awaited_once()
    assert page.fill.await_count == 2
    page.click.assert_awaited_once()


async def test_execute_failing_assertion():
    """Steps succeed but assertion fails -> FAILED with error."""
    agent = _make_agent()

    spec = TestSpec(
        name="Check wrong URL",
        steps=[
            TestStep(action="goto", target="http://localhost:3000/login"),
        ],
        assertions=[
            TestAssertion(type="url_contains", expected="/settings"),
        ],
    )

    # Page URL does NOT contain '/settings'
    page = _make_page_mock(url="http://localhost:3000/dashboard")
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        result = await agent.run_test(spec)

    assert result.status == TestStatus.FAILED
    assert result.error_message is not None
    assert "/settings" in result.error_message
    assert result.steps_passed == 1  # goto succeeded
    assert result.steps_failed == 1  # assertion counts as failure


async def test_execute_step_error():
    """Step throws exception -> FAILED."""
    agent = _make_agent()

    spec = TestSpec(
        name="Click missing element",
        steps=[
            TestStep(action="goto", target="http://localhost:3000"),
            TestStep(action="click", target="#nonexistent-button"),
        ],
    )

    page = _make_page_mock()
    page.click = AsyncMock(side_effect=Exception("Element not found: #nonexistent-button"))
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        result = await agent.run_test(spec)

    assert result.status == TestStatus.FAILED
    assert result.error_message is not None
    assert "Element not found" in result.error_message
    assert result.steps_passed == 1  # goto passed
    assert result.steps_failed == 1  # click failed


async def test_url_contains_assertion():
    """Verify url_contains assertion logic in detail."""
    agent = _make_agent()

    # --- Case 1: URL matches ---
    spec_match = TestSpec(
        name="URL match",
        steps=[TestStep(action="goto", target="http://localhost:3000/dashboard")],
        assertions=[TestAssertion(type="url_contains", expected="/dashboard")],
    )

    page = _make_page_mock(url="http://localhost:3000/dashboard")
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        result = await agent.run_test(spec_match)

    assert result.status == TestStatus.PASSED

    # --- Case 2: URL does NOT match ---
    spec_no_match = TestSpec(
        name="URL no match",
        steps=[TestStep(action="goto", target="http://localhost:3000/dashboard")],
        assertions=[TestAssertion(type="url_contains", expected="/admin")],
    )

    page2 = _make_page_mock(url="http://localhost:3000/dashboard")
    pw_cm2 = _make_playwright_mock(page2)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm2):
        result2 = await agent.run_test(spec_no_match)

    assert result2.status == TestStatus.FAILED
    assert "URL assertion failed" in result2.error_message
    assert "/admin" in result2.error_message


async def test_element_visible_assertion():
    """Verify element_visible assertion logic in detail."""
    agent = _make_agent()

    # --- Case 1: Element IS visible ---
    spec_visible = TestSpec(
        name="Visible check",
        steps=[TestStep(action="goto", target="http://localhost:3000")],
        assertions=[TestAssertion(type="element_visible", target=".header")],
    )

    page = _make_page_mock(is_visible=True)
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        result = await agent.run_test(spec_visible)

    assert result.status == TestStatus.PASSED
    page.is_visible.assert_awaited_with(".header")

    # --- Case 2: Element is NOT visible ---
    spec_hidden = TestSpec(
        name="Not visible check",
        steps=[TestStep(action="goto", target="http://localhost:3000")],
        assertions=[TestAssertion(type="element_visible", target=".missing-el")],
    )

    page2 = _make_page_mock(is_visible=False)
    pw_cm2 = _make_playwright_mock(page2)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm2):
        result2 = await agent.run_test(spec_hidden)

    assert result2.status == TestStatus.FAILED
    assert "Element not visible" in result2.error_message


async def test_execute_state_interface():
    """The execute() BaseAgent interface runs specs from state dict."""
    agent = _make_agent()

    state = {
        "test_specs": [
            {
                "name": "Quick check",
                "steps": [{"action": "goto", "target": "http://localhost:3000"}],
                "assertions": [{"type": "title_contains", "expected": "Dashboard"}],
            }
        ],
    }

    page = _make_page_mock(title="Dashboard - Skopaq")
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        updated = await agent.execute(state)

    results = updated["test_results"]
    assert len(results) == 1
    assert results[0].status == TestStatus.PASSED


async def test_element_hidden_assertion():
    """Verify element_hidden assertion passes when element is not visible."""
    agent = _make_agent()

    spec = TestSpec(
        name="Hidden element check",
        steps=[TestStep(action="goto", target="http://localhost:3000")],
        assertions=[TestAssertion(type="element_hidden", target=".modal")],
    )

    page = _make_page_mock(is_visible=False)
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        result = await agent.run_test(spec)

    assert result.status == TestStatus.PASSED


async def test_text_contains_assertion():
    """Verify text_contains assertion checks element inner text."""
    agent = _make_agent()

    spec = TestSpec(
        name="Text check",
        steps=[TestStep(action="goto", target="http://localhost:3000")],
        assertions=[
            TestAssertion(type="text_contains", target=".greeting", expected="Welcome"),
        ],
    )

    page = _make_page_mock(inner_text="Welcome back, Ada")
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        result = await agent.run_test(spec)

    assert result.status == TestStatus.PASSED
    page.inner_text.assert_awaited_with(".greeting")


async def test_scroll_and_double_click_steps():
    """Verify scroll and double_click step actions work."""
    agent = _make_agent()

    spec = TestSpec(
        name="Scroll and double-click",
        steps=[
            TestStep(action="goto", target="http://localhost:3000"),
            TestStep(action="scroll", target="", value="down"),
            TestStep(action="double_click", target=".editable-cell"),
        ],
    )

    page = _make_page_mock()
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        result = await agent.run_test(spec)

    assert result.status == TestStatus.PASSED
    assert result.steps_passed == 3
    page.evaluate.assert_awaited_once_with("window.scrollBy(0, 500)")
    page.dblclick.assert_awaited_once()


async def test_press_key_step():
    """Verify press_key step delegates to page.keyboard.press."""
    agent = _make_agent()

    spec = TestSpec(
        name="Press Enter",
        steps=[
            TestStep(action="goto", target="http://localhost:3000"),
            TestStep(action="press_key", target="", value="Enter"),
        ],
    )

    page = _make_page_mock()
    pw_cm = _make_playwright_mock(page)

    with patch("src.agents.ui_tester.async_playwright", return_value=pw_cm):
        result = await agent.run_test(spec)

    assert result.status == TestStatus.PASSED
    page.keyboard.press.assert_awaited_once_with("Enter")
