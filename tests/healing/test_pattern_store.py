"""Tests for PatternStore — Cognee semantic + substring fallback."""
from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from src.healing.pattern_store import PatternStore


class TestPatternStore:

    async def test_add_and_find_pattern(self):
        """Add a pattern, then find it by type + substring match."""
        store = PatternStore()
        store.add_pattern("selector_changed", "#login-btn not found", "update to #sign-in-btn")

        matches = await store.find_patterns("selector_changed", "Element #login-btn not found on page")
        assert len(matches) == 1
        assert matches[0]["fix"] == "update to #sign-in-btn"

    async def test_find_no_match(self):
        """Wrong failure type returns no matches even if error pattern overlaps."""
        store = PatternStore()
        store.add_pattern("selector_changed", "#login-btn not found", "fix selector")

        matches = await store.find_patterns("timing_issue", "#login-btn not found")
        assert matches == []

    async def test_limit_results(self):
        """find_patterns respects the limit parameter."""
        store = PatternStore()
        for i in range(10):
            store.add_pattern("selector_changed", "element not found", f"fix-{i}")

        matches = await store.find_patterns("selector_changed", "element not found", limit=3)
        assert len(matches) == 3

    async def test_find_reverse_substring(self):
        """error_msg is a substring of error_pattern (reverse direction)."""
        store = PatternStore()
        store.add_pattern(
            "timing_issue",
            "Timeout waiting for #dashboard-widget to become visible after 5000ms",
            "increase timeout to 10000ms",
        )

        matches = await store.find_patterns("timing_issue", "Timeout waiting for #dashboard-widget")
        assert len(matches) == 1

    async def test_empty_store_returns_empty(self):
        store = PatternStore()
        matches = await store.find_patterns("selector_changed", "something broke")
        assert matches == []

    async def test_multiple_types(self):
        store = PatternStore()
        store.add_pattern("selector_changed", "btn not found", "fix-sel")
        store.add_pattern("timing_issue", "timeout expired", "fix-time")

        sel_matches = await store.find_patterns("selector_changed", "btn not found")
        time_matches = await store.find_patterns("timing_issue", "timeout expired")

        assert len(sel_matches) == 1
        assert sel_matches[0]["fix"] == "fix-sel"
        assert len(time_matches) == 1
        assert time_matches[0]["fix"] == "fix-time"


class TestPatternStoreWithCognee:

    async def test_uses_cognee_when_available(self):
        """PatternStore prefers Cognee semantic search over substring match."""
        mock_cognee = AsyncMock()
        mock_cognee.find_similar.return_value = [
            {"id": "pat-1", "error_message": "btn not found", "fix_applied": {"fix_type": "update_selector"}, "similarity": 0.9}
        ]

        store = PatternStore(cognee_client=mock_cognee)
        results = await store.find_patterns("selector_changed", "button not found")
        assert len(results) == 1
        mock_cognee.find_similar.assert_awaited_once_with("button not found", limit=5)

    async def test_falls_back_without_cognee(self):
        """Without Cognee, PatternStore uses substring matching."""
        store = PatternStore()
        store.add_pattern("selector_changed", "button not found", '{"fix": "test"}')
        results = await store.find_patterns("selector_changed", "button not found")
        assert len(results) == 1

    async def test_falls_back_on_cognee_error(self):
        """If Cognee throws, falls back to substring matching."""
        mock_cognee = AsyncMock()
        mock_cognee.find_similar.side_effect = Exception("Connection refused")

        store = PatternStore(cognee_client=mock_cognee)
        store.add_pattern("selector_changed", "button not found", '{"fix": "fallback"}')
        results = await store.find_patterns("selector_changed", "button not found")
        assert len(results) == 1
        assert results[0]["fix"] == '{"fix": "fallback"}'
