"""ExplorationGraph — the core data structure for autonomous app exploration.

Nodes are PageNode instances (unique page states), edges are Transition instances
(actions that navigate between states).  The graph supports state-equivalence
detection (same URL + same dom_hash = same node), BFS path-finding, coverage
tracking, serialization, and Mermaid diagram export.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from src.discovery.models import (
    Element,
    LearnedPattern,
    PageNode,
    Transition,
)


def _domain_to_app_id(url: str) -> str:
    """Derive a stable app_id from the domain portion of a URL."""
    domain = urlparse(url).netloc or url
    return hashlib.md5(domain.encode()).hexdigest()[:12]


@dataclass
class ExplorationGraph:
    """Directed graph of discovered page states and transitions.

    Key design decisions:
    * **State equivalence** — two PageNodes with the same URL *and* the same
      ``dom_hash`` are treated as one node (the newer one updates the existing
      entry).  Different ``dom_hash`` values for the same URL create *variants*.
    * **Internal indexes** — ``_node_index``, ``_url_hash_index``, and
      ``_adjacency`` are rebuilt in ``__post_init__`` and kept in sync by
      ``add_node`` / ``add_edge``.
    """

    app_url: str

    # Public collections
    nodes: list[PageNode] = field(default_factory=list)
    edges: list[Transition] = field(default_factory=list)
    learned_patterns: list[LearnedPattern] = field(default_factory=list)

    # Derived
    app_id: str = field(init=False)

    # Internal indexes (not serialised)
    _node_index: dict[str, PageNode] = field(
        default_factory=dict, init=False, repr=False
    )
    _url_hash_index: dict[str, str] = field(
        default_factory=dict, init=False, repr=False
    )
    _adjacency: dict[str, list[Transition]] = field(
        default_factory=lambda: defaultdict(list), init=False, repr=False
    )
    _reverse_adjacency: dict[str, list[Transition]] = field(
        default_factory=lambda: defaultdict(list), init=False, repr=False
    )

    def __post_init__(self) -> None:
        self.app_id = _domain_to_app_id(self.app_url)
        self._rebuild_indexes()

    # ------------------------------------------------------------------
    # Index helpers
    # ------------------------------------------------------------------

    def _rebuild_indexes(self) -> None:
        self._node_index = {}
        self._url_hash_index = {}
        self._adjacency = defaultdict(list)
        self._reverse_adjacency = defaultdict(list)
        for node in self.nodes:
            self._node_index[node.id] = node
            key = f"{node.url}|{node.dom_hash}"
            self._url_hash_index[key] = node.id
        for edge in self.edges:
            self._adjacency[edge.source_node_id].append(edge)
            self._reverse_adjacency[edge.target_node_id].append(edge)

    # ------------------------------------------------------------------
    # Node operations
    # ------------------------------------------------------------------

    def add_node(self, node: PageNode) -> str:
        """Add a page node.  Returns the node id.

        If a node with the same ``url`` and ``dom_hash`` already exists, the
        existing node is *updated* in-place (title, elements, etc.) and no new
        entry is created.  A different ``dom_hash`` for the same URL creates a
        new variant node.
        """
        key = f"{node.url}|{node.dom_hash}"
        existing_id = self._url_hash_index.get(key)
        if existing_id is not None:
            existing = self._node_index[existing_id]
            # Update mutable fields from the newer snapshot.
            existing.title = node.title
            existing.elements = node.elements
            existing.exploration_coverage = node.exploration_coverage
            existing.priority = node.priority
            existing.screenshot_b64 = node.screenshot_b64
            existing.last_visited_at = node.last_visited_at
            existing.status = node.status
            return existing_id

        # New node (or new variant)
        self.nodes.append(node)
        self._node_index[node.id] = node
        self._url_hash_index[key] = node.id
        return node.id

    def find_node(self, url: str, dom_hash: str | None) -> PageNode | None:
        """Look up a node by URL + dom_hash.  Returns ``None`` if not found."""
        key = f"{url}|{dom_hash}"
        node_id = self._url_hash_index.get(key)
        if node_id is None:
            return None
        return self._node_index.get(node_id)

    # ------------------------------------------------------------------
    # Edge operations
    # ------------------------------------------------------------------

    def add_edge(self, edge: Transition) -> str:
        """Add a transition edge.  Returns the edge id.

        If an edge with the same source, target, and element_selector already
        exists, the existing edge is updated (execution_count, reliability, etc.)
        and no duplicate is created.
        """
        for existing in self._adjacency.get(edge.source_node_id, []):
            if (
                existing.target_node_id == edge.target_node_id
                and existing.action.element_selector == edge.action.element_selector
            ):
                # Update mutable fields on the existing edge
                existing.action = edge.action
                existing.reliability_score = max(
                    existing.reliability_score, edge.reliability_score
                )
                return existing.id

        self.edges.append(edge)
        self._adjacency[edge.source_node_id].append(edge)
        self._reverse_adjacency[edge.target_node_id].append(edge)
        return edge.id

    def get_edges_from(self, node_id: str) -> list[Transition]:
        """Return all outgoing edges from *node_id*."""
        return list(self._adjacency.get(node_id, []))

    def get_edges_to(self, node_id: str) -> list[Transition]:
        """Return all incoming edges to *node_id*."""
        return list(self._reverse_adjacency.get(node_id, []))

    # ------------------------------------------------------------------
    # Exploration helpers
    # ------------------------------------------------------------------

    def get_unexplored_elements(self, node_id: str) -> list[Element]:
        """Return elements on *node_id* that have not been explored yet."""
        node = self._node_index.get(node_id)
        if node is None:
            return []
        return [e for e in node.elements if not e.explored]

    def get_coverage(self) -> float:
        """Return average exploration coverage across all nodes (0.0 – 1.0)."""
        if not self.nodes:
            return 0.0
        return sum(n.exploration_coverage for n in self.nodes) / len(self.nodes)

    def get_high_priority_nodes(
        self, min_priority: float = 0.5
    ) -> list[PageNode]:
        """Return nodes whose priority >= *min_priority*, sorted descending."""
        return sorted(
            [n for n in self.nodes if n.priority >= min_priority],
            key=lambda n: n.priority,
            reverse=True,
        )

    # ------------------------------------------------------------------
    # Path-finding (BFS)
    # ------------------------------------------------------------------

    def find_paths(
        self, start: str, end: str, max_depth: int = 10
    ) -> list[list[Transition]]:
        """BFS to find all simple paths from *start* to *end*.

        Returns a list of paths, where each path is a list of
        :class:`Transition` objects.  Paths longer than *max_depth* edges are
        discarded.
        """
        if start not in self._node_index or end not in self._node_index:
            return []

        results: list[list[Transition]] = []
        # (current_node_id, path_so_far, visited_set)
        queue: deque[tuple[str, list[Transition], set[str]]] = deque()
        queue.append((start, [], {start}))

        while queue:
            current, path, visited = queue.popleft()
            if len(path) > max_depth:
                continue
            for edge in self._adjacency.get(current, []):
                if edge.target_node_id == end:
                    results.append(path + [edge])
                elif edge.target_node_id not in visited:
                    queue.append((
                        edge.target_node_id,
                        path + [edge],
                        visited | {edge.target_node_id},
                    ))
        return results

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Serialize the graph to a plain dict (JSON-safe)."""
        return {
            "app_url": self.app_url,
            "app_id": self.app_id,
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "learned_patterns": [p.to_dict() for p in self.learned_patterns],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ExplorationGraph:
        """Restore an ExplorationGraph from a dict produced by ``to_dict``."""
        nodes = [PageNode.from_dict(n) for n in d.get("nodes", [])]
        edges = [Transition.from_dict(e) for e in d.get("edges", [])]
        patterns = [
            LearnedPattern.from_dict(p) for p in d.get("learned_patterns", [])
        ]
        graph = cls(
            app_url=d["app_url"],
            nodes=nodes,
            edges=edges,
            learned_patterns=patterns,
        )
        return graph

    # ------------------------------------------------------------------
    # Visualization
    # ------------------------------------------------------------------

    def to_mermaid(self) -> str:
        """Generate a Mermaid graph-TD diagram string."""
        lines = ["graph TD"]
        for node in self.nodes:
            safe_title = node.title.replace('"', "'")
            lines.append(f'    {node.id}["{safe_title}"]')
        for edge in self.edges:
            label = edge.action.element_label or edge.action.type
            safe_label = label.replace('"', "'")
            lines.append(
                f'    {edge.source_node_id} -->|"{safe_label}"| {edge.target_node_id}'
            )
        return "\n".join(lines)
