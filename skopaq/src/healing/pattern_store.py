"""In-memory + Cognee healing pattern store."""
import structlog

logger = structlog.get_logger()


class PatternStore:
    """Pattern matching for self-healing with optional Cognee semantic search."""

    def __init__(self, database=None, cognee_client=None):
        self._db = database
        self._cognee = cognee_client
        self._cache: list[dict] = []

    def add_pattern(self, failure_type: str, error_pattern: str, fix: str) -> None:
        self._cache.append({
            "failure_type": failure_type,
            "error_pattern": error_pattern,
            "fix": fix,
        })

    async def find_patterns(self, failure_type: str, error_msg: str, limit: int = 5) -> list[dict]:
        """Find matching patterns — Cognee semantic search with substring fallback."""
        if self._cognee:
            try:
                return await self._cognee.find_similar(error_msg, limit=limit)
            except Exception as e:
                logger.warning("cognee_fallback", error=str(e))

        # Fallback: substring matching
        matches = []
        for p in self._cache:
            if p["failure_type"] == failure_type:
                if p["error_pattern"] in error_msg or error_msg in p["error_pattern"]:
                    matches.append(p)
        return matches[:limit]

    async def load_from_db(self) -> None:
        """Load cached patterns from PostgreSQL."""
        if not self._db:
            return
        rows = await self._db.fetch(
            "SELECT failure_type, error_pattern, fix_type, fix_details FROM healing_patterns ORDER BY success_count DESC LIMIT 100"
        )
        for r in rows:
            self._cache.append({
                "failure_type": r["failure_type"],
                "error_pattern": r["error_pattern"],
                "fix": r.get("fix_details", ""),
            })

    async def persist(self, failure_type: str, error_pattern: str, fix: str) -> None:
        """Save pattern to DB for future sessions."""
        if not self._db:
            return
        await self._db.save_healing_pattern({
            "failure_type": failure_type,
            "error_pattern": error_pattern,
            "fix_type": failure_type,
            "fix_details": {"fix": fix},
        })
