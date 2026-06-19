"""Base agent class — simplified from monorepo BaseAgent."""
from abc import ABC, abstractmethod

import structlog

from src.core.ai_client import AIClient

logger = structlog.get_logger()


class BaseAgent(ABC):
    """Abstract base for all Skopaq agents."""

    # Default tier — subclasses can override
    DEFAULT_TIER: str = "standard"

    def __init__(self, model: str | None = None):
        from src.core.config import get_settings

        settings = get_settings()
        self.ai = AIClient(
            model=model or settings.model,
            fast_model=settings.fast_model,
            premium_model=settings.premium_model,
            api_base=settings.api_base,
            budget_limit=settings.budget_limit,
        )
        self.logger = logger.bind(agent=self.__class__.__name__)

    @abstractmethod
    def _get_system_prompt(self) -> str:
        """Return the system prompt for this agent."""

    @abstractmethod
    async def execute(self, state: dict) -> dict:
        """Execute agent logic, return updated state."""

    async def _call_ai(
        self,
        messages: list[dict],
        *,
        system: str | None = None,
        tier: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        images: list[bytes] | None = None,
        json_mode: bool = False,
    ) -> str:
        """Unified AI call — wraps AIClient.complete()."""
        system = system or self._get_system_prompt()
        tier = tier or self.DEFAULT_TIER
        return await self.ai.complete(
            messages=messages,
            system=system,
            tier=tier,
            max_tokens=max_tokens,
            temperature=temperature,
            images=images,
            json_mode=json_mode,
        )
