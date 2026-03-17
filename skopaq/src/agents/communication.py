"""Inter-agent communication — async in-process message bus.

Provides peer-to-peer messaging between agents without routing through the
LangGraph supervisor state.  Agents register themselves by name, then can:

- **request**: Send a message to a specific agent and await its response.
- **broadcast**: Send a message to all registered agents.
- **subscribe**: Listen for broadcast messages on a topic.

This is intentionally simple — no Kafka, no external deps.  The bus lives in
the process and resets between runs.  For the OSS product this is the right
trade-off: zero infrastructure, zero latency, easy to test.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable

import structlog

logger = structlog.get_logger()


@dataclass
class AgentMessage:
    """A message sent between agents."""

    from_agent: str
    to_agent: str | None  # None = broadcast
    topic: str
    payload: dict[str, Any]
    reply_to: str | None = None  # correlation ID for request-response


@dataclass
class AgentResponse:
    """Response to a request message."""

    from_agent: str
    success: bool
    payload: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


# Type alias for message handlers
MessageHandler = Callable[[AgentMessage], Awaitable[AgentResponse | None]]


class AgentBus:
    """Singleton async message bus for inter-agent communication.

    Usage::

        bus = AgentBus.get()

        # In agent A — register and handle requests
        bus.register("SelfHealer", handler=self._handle_message)

        # In agent B — send a request
        response = await bus.request(
            from_agent="UITester",
            to_agent="SelfHealer",
            topic="diagnose_failure",
            payload={"error": "selector not found", "selector": "#btn"},
        )

        # Broadcast to all agents
        await bus.broadcast(
            from_agent="AutoDiscovery",
            topic="pages_discovered",
            payload={"count": 12, "urls": [...]},
        )
    """

    _instance: AgentBus | None = None

    def __init__(self) -> None:
        self._handlers: dict[str, MessageHandler] = {}
        self._topic_subscribers: dict[str, list[MessageHandler]] = {}
        self._pending: dict[str, asyncio.Future[AgentResponse]] = {}
        self._counter = 0

    @classmethod
    def get(cls) -> AgentBus:
        """Return the singleton bus instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        """Reset the bus (useful between test runs)."""
        cls._instance = None

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, agent_name: str, handler: MessageHandler) -> None:
        """Register an agent with a handler for incoming requests."""
        self._handlers[agent_name] = handler
        logger.debug("agent_registered", agent=agent_name)

    def unregister(self, agent_name: str) -> None:
        """Remove an agent from the bus."""
        self._handlers.pop(agent_name, None)

    def subscribe(self, topic: str, handler: MessageHandler) -> None:
        """Subscribe to broadcast messages on a topic."""
        self._topic_subscribers.setdefault(topic, []).append(handler)

    @property
    def registered_agents(self) -> list[str]:
        """List of currently registered agent names."""
        return list(self._handlers.keys())

    # ------------------------------------------------------------------
    # Messaging
    # ------------------------------------------------------------------

    async def request(
        self,
        *,
        from_agent: str,
        to_agent: str,
        topic: str,
        payload: dict[str, Any],
        timeout: float = 30.0,
    ) -> AgentResponse:
        """Send a request to a specific agent and wait for its response.

        Raises ``TimeoutError`` if the target agent doesn't respond in time.
        Raises ``KeyError`` if the target agent is not registered.
        """
        if to_agent not in self._handlers:
            return AgentResponse(
                from_agent=to_agent,
                success=False,
                error=f"Agent '{to_agent}' is not registered on the bus",
            )

        msg = AgentMessage(
            from_agent=from_agent,
            to_agent=to_agent,
            topic=topic,
            payload=payload,
        )

        handler = self._handlers[to_agent]
        logger.debug(
            "bus_request",
            from_agent=from_agent,
            to_agent=to_agent,
            topic=topic,
        )

        try:
            result = await asyncio.wait_for(handler(msg), timeout=timeout)
            if result is None:
                return AgentResponse(from_agent=to_agent, success=True)
            return result
        except asyncio.TimeoutError:
            logger.warning("bus_request_timeout", to_agent=to_agent, topic=topic)
            return AgentResponse(
                from_agent=to_agent,
                success=False,
                error=f"Timeout waiting for '{to_agent}' to respond",
            )
        except Exception as exc:
            logger.error("bus_request_error", to_agent=to_agent, error=str(exc))
            return AgentResponse(
                from_agent=to_agent,
                success=False,
                error=str(exc),
            )

    async def broadcast(
        self,
        *,
        from_agent: str,
        topic: str,
        payload: dict[str, Any],
    ) -> list[AgentResponse]:
        """Broadcast a message to all topic subscribers.

        Returns responses from all subscribers (fire-and-collect).
        """
        msg = AgentMessage(
            from_agent=from_agent,
            to_agent=None,
            topic=topic,
            payload=payload,
        )

        subscribers = self._topic_subscribers.get(topic, [])
        if not subscribers:
            logger.debug("bus_broadcast_no_subscribers", topic=topic)
            return []

        logger.debug(
            "bus_broadcast",
            from_agent=from_agent,
            topic=topic,
            subscriber_count=len(subscribers),
        )

        tasks = [handler(msg) for handler in subscribers]
        raw_results = await asyncio.gather(*tasks, return_exceptions=True)

        responses: list[AgentResponse] = []
        for r in raw_results:
            if isinstance(r, Exception):
                responses.append(
                    AgentResponse(from_agent="unknown", success=False, error=str(r))
                )
            elif r is None:
                responses.append(AgentResponse(from_agent="unknown", success=True))
            else:
                responses.append(r)

        return responses

    async def query_agents(
        self,
        *,
        from_agent: str,
        topic: str,
        payload: dict[str, Any],
        timeout: float = 30.0,
    ) -> list[AgentResponse]:
        """Send a request to ALL registered agents and collect responses.

        Useful for consensus-style queries (e.g., "what do you all think the
        root cause is?").
        """
        tasks = []
        for agent_name in self._handlers:
            if agent_name == from_agent:
                continue
            tasks.append(
                self.request(
                    from_agent=from_agent,
                    to_agent=agent_name,
                    topic=topic,
                    payload=payload,
                    timeout=timeout,
                )
            )

        if not tasks:
            return []

        return list(await asyncio.gather(*tasks))
