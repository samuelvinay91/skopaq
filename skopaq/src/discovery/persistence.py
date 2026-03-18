"""Graph persistence — save/load ExplorationGraph to database."""
from __future__ import annotations

import json
from typing import Any

try:
    import structlog
    logger = structlog.get_logger()
except ImportError:
    import logging
    logger = logging.getLogger(__name__)

from src.discovery.graph import ExplorationGraph


class GraphStore:
    """Save and load ExplorationGraphs from the database."""

    def __init__(self, db: Any) -> None:
        self._db = db

    async def save(self, graph: ExplorationGraph, *, run_id: str = "") -> None:
        """Save graph to exploration_graphs table."""
        data = graph.to_dict()
        await self._db.execute(
            """INSERT INTO exploration_graphs
               (app_url, app_id, run_id, nodes, edges,
                learned_patterns, coverage, page_count, edge_count)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
            graph.app_url,
            graph.app_id,
            run_id or None,
            json.dumps(data["nodes"]),
            json.dumps(data["edges"]),
            json.dumps(data["learned_patterns"]),
            graph.get_coverage(),
            len(graph.nodes),
            len(graph.edges),
        )
        logger.info("graph_saved", app_id=graph.app_id, nodes=len(graph.nodes))

    async def load_latest(self, app_url: str) -> ExplorationGraph | None:
        """Load the most recent graph for an app URL."""
        from src.discovery.graph import _domain_to_app_id

        app_id = _domain_to_app_id(app_url)

        row = await self._db.fetch_one(
            """SELECT nodes, edges, learned_patterns, app_url, app_id
               FROM exploration_graphs
               WHERE app_id = $1
               ORDER BY created_at DESC
               LIMIT 1""",
            app_id,
        )
        if not row:
            return None

        return ExplorationGraph.from_dict({
            "app_url": row["app_url"],
            "app_id": row["app_id"],
            "nodes": row["nodes"] if isinstance(row["nodes"], list) else json.loads(row["nodes"]),
            "edges": row["edges"] if isinstance(row["edges"], list) else json.loads(row["edges"]),
            "learned_patterns": (
                row["learned_patterns"]
                if isinstance(row["learned_patterns"], list)
                else json.loads(row["learned_patterns"])
            ),
        })
