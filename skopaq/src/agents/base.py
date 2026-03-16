"""Base agent class — simplified from monorepo BaseAgent."""
from abc import ABC, abstractmethod

import structlog

from src.core.ai_client import AIClient

logger = structlog.get_logger()


class BaseAgent(ABC):
    """Abstract base for all Skopaq agents."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        from src.core.config import get_settings

        settings = get_settings()
        self.ai = AIClient(
            api_key=api_key or settings.anthropic_api_key,
            model=model or settings.model,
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
        max_tokens: int = 4096,
        temperature: float = 0.0,
        images: list[bytes] | None = None,
        json_mode: bool = False,
    ) -> str:
        """Unified AI call — wraps AIClient.complete()."""
        system = system or self._get_system_prompt()
        return await self.ai.complete(
            messages=messages,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
            images=images,
            json_mode=json_mode,
        )
