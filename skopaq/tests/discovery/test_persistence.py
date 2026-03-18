"""Tests for graph persistence."""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.discovery.persistence import GraphStore


class TestGraphStore:
    @pytest.mark.asyncio
    async def test_save_graph(self):
        db = AsyncMock()
        db.execute = AsyncMock(return_value=None)
        store = GraphStore(db)

        from src.discovery.graph import ExplorationGraph
        from src.discovery.models import PageNode
        g = ExplorationGraph(app_url="https://example.com")
        g.add_node(PageNode(url="https://example.com", title="Home", dom_hash="h1"))

        await store.save(g, run_id="run-123")
        db.execute.assert_called_once()

    @pytest.mark.asyncio
    async def test_load_latest(self):
        db = AsyncMock()
        db.fetch_one = AsyncMock(return_value={
            "nodes": [{"id": "n1", "url": "https://example.com", "title": "Home",
                       "dom_hash": "h1", "elements": [], "page_type": "unknown",
                       "priority": 0.5, "exploration_coverage": 0.0, "depth": 0,
                       "requires_auth": False, "status": "discovered",
                       "discovered_at": "", "last_visited_at": ""}],
            "edges": [],
            "learned_patterns": [],
            "app_url": "https://example.com",
            "app_id": "abc123",
        })
        store = GraphStore(db)
        graph = await store.load_latest("https://example.com")
        assert graph is not None
        assert len(graph.nodes) == 1

    @pytest.mark.asyncio
    async def test_load_returns_none_when_not_found(self):
        db = AsyncMock()
        db.fetch_one = AsyncMock(return_value=None)
        store = GraphStore(db)
        graph = await store.load_latest("https://nonexistent.com")
        assert graph is None

    @pytest.mark.asyncio
    async def test_save_includes_correct_values(self):
        """Verify the SQL parameters passed to execute contain expected data."""
        db = AsyncMock()
        db.execute = AsyncMock(return_value=None)
        store = GraphStore(db)

        from src.discovery.graph import ExplorationGraph
        from src.discovery.models import PageNode, LearnedPattern
        g = ExplorationGraph(app_url="https://example.com")
        g.add_node(PageNode(url="https://example.com", title="Home", dom_hash="h1"))
        g.learned_patterns.append(LearnedPattern(
            trigger="cookie-banner", classification="dismissable_overlay",
            action="dismiss", confidence=1.0, source_run_id="run-1",
        ))

        await store.save(g, run_id="run-456")
        args = db.execute.call_args
        # positional[0] = SQL string, [1..9] = bind params
        positional = args[0]
        assert positional[1] == "https://example.com"  # app_url
        assert positional[2] == g.app_id               # app_id
        assert positional[3] == "run-456"               # run_id
        # page_count = 1, edge_count = 0
        assert positional[8] == 1   # page_count
        assert positional[9] == 0   # edge_count

    @pytest.mark.asyncio
    async def test_save_without_run_id(self):
        """Save with no run_id stores None."""
        db = AsyncMock()
        db.execute = AsyncMock(return_value=None)
        store = GraphStore(db)

        from src.discovery.graph import ExplorationGraph
        g = ExplorationGraph(app_url="https://example.com")

        await store.save(g)
        args = db.execute.call_args[0]
        assert args[3] is None  # run_id should be None

    @pytest.mark.asyncio
    async def test_load_latest_with_json_string_columns(self):
        """When DB returns JSON strings instead of dicts, they should be parsed."""
        import json
        db = AsyncMock()
        db.fetch_one = AsyncMock(return_value={
            "nodes": json.dumps([{"id": "n1", "url": "https://example.com",
                                  "title": "Home", "dom_hash": "h1", "elements": [],
                                  "page_type": "unknown", "priority": 0.5,
                                  "exploration_coverage": 0.0, "depth": 0,
                                  "requires_auth": False, "status": "discovered",
                                  "discovered_at": "", "last_visited_at": ""}]),
            "edges": json.dumps([]),
            "learned_patterns": json.dumps([]),
            "app_url": "https://example.com",
            "app_id": "abc123",
        })
        store = GraphStore(db)
        graph = await store.load_latest("https://example.com")
        assert graph is not None
        assert len(graph.nodes) == 1
