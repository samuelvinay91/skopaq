"""Simplified Cognee client for semantic healing memory."""
import httpx
import structlog

logger = structlog.get_logger()


class CogneeHealingClient:
    """Connects to the Cognee container for semantic pattern search."""

    def __init__(self, base_url: str = "http://cognee:8000"):
        self.base_url = base_url.rstrip("/")

    async def _post(self, path: str, data: dict) -> dict | list:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{self.base_url}{path}", json=data)
            resp.raise_for_status()
            return resp.json()

    async def store_pattern(
        self,
        error_type: str,
        error_message: str,
        fix_applied: dict,
    ) -> str:
        """Store a healing pattern with embeddings for semantic search."""
        result = await self._post("/api/v1/add", {
            "data": {
                "type": "healing_pattern",
                "error_type": error_type,
                "error_message": error_message,
                "fix_applied": fix_applied,
            },
            "dataset_name": "healing_patterns",
        })
        return result.get("id", "")

    async def find_similar(
        self,
        error_message: str,
        limit: int = 5,
        threshold: float = 0.7,
    ) -> list[dict]:
        """Semantic search for similar past failures."""
        try:
            results = await self._post("/api/v1/search", {
                "query": error_message,
                "dataset_name": "healing_patterns",
                "top_k": limit,
            })
            if isinstance(results, list):
                return [r for r in results if r.get("similarity", 0) >= threshold]
            return []
        except Exception as e:
            logger.warning("cognee_search_failed", error=str(e))
            return []

    async def record_outcome(self, pattern_id: str, success: bool) -> None:
        """Track success/failure of a pattern application."""
        try:
            await self._post("/api/v1/update", {
                "id": pattern_id,
                "data": {"outcome": "success" if success else "failure"},
            })
        except Exception as e:
            logger.warning("cognee_record_failed", error=str(e))
