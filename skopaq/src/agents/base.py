"""Base agent class — deep agent with reflexion, planning, and communication."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any

import structlog

from src.core.ai_client import AIClient

logger = structlog.get_logger()


class BaseAgent(ABC):
    """Abstract base for all Skopaq agents.

    Provides three deep-agent capabilities on top of basic AI calling:

    1. **Reflexion** — ``_call_ai_with_reflexion()`` executes, self-critiques,
       and refines the response until quality meets a threshold.

    2. **Multi-step planning** — ``_plan_and_execute()`` decomposes a complex
       task into ordered sub-tasks, executes each, and aggregates results.

    3. **Inter-agent communication** — ``_send_to_agent()`` /
       ``_broadcast()`` / ``_query_all_agents()`` for peer-to-peer messaging
       via the ``AgentBus`` singleton.
    """

    # Default tier — subclasses can override
    DEFAULT_TIER: str = "standard"

    # Agent name used for bus registration (defaults to class name)
    AGENT_NAME: str | None = None

    def __init__(self, model: str | None = None):
        from src.core.config import get_settings

        settings = get_settings()
        self.ai = AIClient(
            model=model or settings.model,
            fast_model=settings.fast_model,
            premium_model=settings.premium_model,
            budget_limit=settings.budget_limit,
        )
        self.logger = logger.bind(agent=self.__class__.__name__)

        # Register on the agent bus
        self._agent_name = self.AGENT_NAME or self.__class__.__name__
        self._register_on_bus()

    def _register_on_bus(self) -> None:
        """Register this agent on the communication bus."""
        from src.agents.communication import AgentBus

        bus = AgentBus.get()
        bus.register(self._agent_name, self._handle_bus_message)

    @abstractmethod
    def _get_system_prompt(self) -> str:
        """Return the system prompt for this agent."""

    @abstractmethod
    async def execute(self, state: dict) -> dict:
        """Execute agent logic, return updated state."""

    # ==================================================================
    # Core AI call
    # ==================================================================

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

    # ==================================================================
    # 1. REFLEXION — self-critique loop
    # ==================================================================

    async def _call_ai_with_reflexion(
        self,
        messages: list[dict],
        *,
        critique_prompt: str | None = None,
        quality_threshold: float = 0.8,
        max_refinements: int = 2,
        system: str | None = None,
        tier: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        json_mode: bool = False,
    ) -> str:
        """Execute → Critique → Refine loop.

        1. Generate an initial response.
        2. Self-critique: ask the model to rate quality and list issues.
        3. If quality < threshold, refine with critique feedback.
        4. Repeat up to ``max_refinements`` times.

        Returns the best response (highest quality score).
        """
        system = system or self._get_system_prompt()
        tier = tier or self.DEFAULT_TIER

        # --- Step 1: Initial response ---
        response = await self._call_ai(
            messages=messages,
            system=system,
            tier=tier,
            max_tokens=max_tokens,
            temperature=temperature,
            json_mode=json_mode,
        )

        best_response = response
        best_quality = 0.0

        for iteration in range(max_refinements):
            # --- Step 2: Self-critique ---
            critique = await self._critique_response(
                original_messages=messages,
                response=response,
                critique_prompt=critique_prompt,
                system=system,
                tier=tier,
            )

            quality = critique.get("quality_score", 1.0)
            issues = critique.get("issues", [])

            self.logger.info(
                "reflexion_critique",
                iteration=iteration + 1,
                quality=quality,
                issue_count=len(issues),
            )

            if quality > best_quality:
                best_quality = quality
                best_response = response

            # Good enough — stop refining
            if quality >= quality_threshold:
                self.logger.info("reflexion_passed", quality=quality)
                break

            # --- Step 3: Refine ---
            if not issues:
                break

            refine_prompt = (
                f"Your previous response had these issues (quality score: {quality}):\n"
                + "\n".join(f"- {issue}" for issue in issues)
                + "\n\nPlease improve your response addressing these issues."
                + f"\n\nOriginal response:\n{response}"
            )

            response = await self._call_ai(
                messages=messages + [
                    {"role": "assistant", "content": response},
                    {"role": "user", "content": refine_prompt},
                ],
                system=system,
                tier=tier,
                max_tokens=max_tokens,
                temperature=temperature,
                json_mode=json_mode,
            )

            # Check if the refined version is better
            if quality > best_quality:
                best_quality = quality
                best_response = response

        return best_response

    async def _critique_response(
        self,
        original_messages: list[dict],
        response: str,
        critique_prompt: str | None,
        system: str,
        tier: str,
    ) -> dict:
        """Ask the model to self-critique its own response.

        Returns ``{"quality_score": float, "issues": [str], "strengths": [str]}``.
        """
        default_critique = (
            "Evaluate the quality of this response. Consider:\n"
            "1. Completeness — does it address everything asked?\n"
            "2. Correctness — are there factual errors or logical flaws?\n"
            "3. Specificity — are suggestions concrete and actionable?\n"
            "4. Format — is the output well-structured?\n\n"
            "Respond with JSON:\n"
            '{"quality_score": 0.0-1.0, "issues": ["..."], "strengths": ["..."]}'
        )

        critique_msg = critique_prompt or default_critique

        user_content = original_messages[-1].get("content", "") if original_messages else ""

        raw = await self._call_ai(
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Original request:\n{user_content}\n\n"
                        f"Response to evaluate:\n{response}\n\n"
                        f"{critique_msg}"
                    ),
                }
            ],
            system="You are a strict quality evaluator. Be honest and critical.",
            tier=tier,
            max_tokens=1024,
            json_mode=True,
        )

        return self._parse_json_safe(raw, {"quality_score": 0.5, "issues": [], "strengths": []})

    # ==================================================================
    # 2. MULTI-STEP PLANNING — task decomposition
    # ==================================================================

    async def _plan_and_execute(
        self,
        task: str,
        *,
        context: dict[str, Any] | None = None,
        max_steps: int = 10,
        tier: str | None = None,
    ) -> dict[str, Any]:
        """Decompose a complex task into sub-tasks, then execute each.

        1. Ask the model to break the task into ordered steps.
        2. Execute each step sequentially (each step gets results of prior steps).
        3. Return aggregated results.

        Args:
            task: Natural-language description of the complex task.
            context: Optional context dict passed to each sub-task.
            max_steps: Maximum sub-tasks to generate.
            tier: Model tier to use.

        Returns:
            ``{"steps": [...], "final_result": str, "step_count": int}``
        """
        tier = tier or self.DEFAULT_TIER

        # --- Step 1: Decompose ---
        plan = await self._decompose_task(task, context, max_steps, tier)
        steps = plan.get("steps", [])

        if not steps:
            self.logger.warning("plan_empty", task=task[:100])
            return {"steps": [], "final_result": "", "step_count": 0}

        self.logger.info("plan_created", step_count=len(steps))

        # --- Step 2: Execute each step ---
        completed_steps: list[dict] = []

        for i, step in enumerate(steps):
            step_desc = step.get("description", step.get("step", f"Step {i + 1}"))
            self.logger.info("plan_execute_step", step=i + 1, total=len(steps), desc=step_desc[:80])

            # Build context from prior steps
            step_context = (
                f"Overall task: {task}\n\n"
                f"Step {i + 1} of {len(steps)}: {step_desc}\n"
            )

            if completed_steps:
                prior_summary = "\n".join(
                    f"Step {s['step_number']}: {s['description']}\n  Result: {s['result'][:200]}"
                    for s in completed_steps
                )
                step_context += f"\nCompleted steps:\n{prior_summary}\n"

            if context:
                step_context += f"\nAdditional context: {json.dumps(context)}\n"

            step_context += "\nExecute this step and provide the result."

            result = await self._call_ai(
                messages=[{"role": "user", "content": step_context}],
                tier=tier,
                max_tokens=4096,
            )

            completed_steps.append({
                "step_number": i + 1,
                "description": step_desc,
                "result": result,
            })

        # --- Step 3: Synthesize ---
        synthesis_prompt = (
            f"Task: {task}\n\n"
            "All steps completed:\n"
            + "\n".join(
                f"Step {s['step_number']}: {s['description']}\n  Result: {s['result'][:500]}"
                for s in completed_steps
            )
            + "\n\nSynthesize the results into a final comprehensive answer."
        )

        final_result = await self._call_ai(
            messages=[{"role": "user", "content": synthesis_prompt}],
            tier=tier,
            max_tokens=4096,
        )

        return {
            "steps": completed_steps,
            "final_result": final_result,
            "step_count": len(completed_steps),
        }

    async def _decompose_task(
        self,
        task: str,
        context: dict[str, Any] | None,
        max_steps: int,
        tier: str,
    ) -> dict:
        """Ask the model to decompose a task into ordered sub-steps."""
        context_str = ""
        if context:
            context_str = f"\nContext: {json.dumps(context)}\n"

        prompt = (
            f"Decompose this task into {max_steps} or fewer ordered steps.\n\n"
            f"Task: {task}\n"
            f"{context_str}\n"
            "Each step should be:\n"
            "- Specific and actionable\n"
            "- Completable independently (given prior step results)\n"
            "- Ordered by dependency\n\n"
            "Respond with JSON:\n"
            '{"steps": [{"step": 1, "description": "...", "depends_on": []}]}'
        )

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            system="You are a task planner. Break complex tasks into clear, ordered steps.",
            tier=tier,
            max_tokens=2048,
            json_mode=True,
        )

        return self._parse_json_safe(raw, {"steps": []})

    # ==================================================================
    # 3. INTER-AGENT COMMUNICATION
    # ==================================================================

    async def _send_to_agent(
        self,
        to_agent: str,
        topic: str,
        payload: dict[str, Any],
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        """Send a request to another agent and await its response.

        Args:
            to_agent: Name of the target agent (e.g., "SelfHealerAgent").
            topic: Message topic (e.g., "diagnose_failure").
            payload: Data to send.
            timeout: Seconds to wait for a response.

        Returns:
            The response payload, or ``{"error": "..."}`` on failure.
        """
        from src.agents.communication import AgentBus

        bus = AgentBus.get()
        response = await bus.request(
            from_agent=self._agent_name,
            to_agent=to_agent,
            topic=topic,
            payload=payload,
            timeout=timeout,
        )

        if response.success:
            return response.payload
        else:
            self.logger.warning(
                "agent_request_failed",
                to_agent=to_agent,
                topic=topic,
                error=response.error,
            )
            return {"error": response.error}

    async def _broadcast(
        self,
        topic: str,
        payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Broadcast a message to all agents subscribed to a topic.

        Returns list of response payloads.
        """
        from src.agents.communication import AgentBus

        bus = AgentBus.get()
        responses = await bus.broadcast(
            from_agent=self._agent_name,
            topic=topic,
            payload=payload,
        )

        return [
            r.payload if r.success else {"error": r.error}
            for r in responses
        ]

    async def _query_all_agents(
        self,
        topic: str,
        payload: dict[str, Any],
        timeout: float = 30.0,
    ) -> list[dict[str, Any]]:
        """Query all registered agents and collect their responses.

        Useful for consensus (e.g., "what's the root cause?").
        """
        from src.agents.communication import AgentBus

        bus = AgentBus.get()
        responses = await bus.query_agents(
            from_agent=self._agent_name,
            topic=topic,
            payload=payload,
            timeout=timeout,
        )

        return [
            {"agent": r.from_agent, "success": r.success, **r.payload}
            if r.success
            else {"agent": r.from_agent, "success": False, "error": r.error}
            for r in responses
        ]

    async def _handle_bus_message(self, msg) -> Any:
        """Default handler for incoming bus messages.

        Subclasses can override to handle specific topics.
        """
        from src.agents.communication import AgentResponse

        self.logger.debug(
            "bus_message_received",
            from_agent=msg.from_agent,
            topic=msg.topic,
        )
        return AgentResponse(
            from_agent=self._agent_name,
            success=True,
            payload={"status": "received", "agent": self._agent_name},
        )

    # ==================================================================
    # Utilities
    # ==================================================================

    @staticmethod
    def _parse_json_safe(text: str, default: dict) -> dict:
        """Best-effort JSON parse with fallback."""
        try:
            return json.loads(text)
        except (json.JSONDecodeError, TypeError):
            pass

        # Try extracting from markdown fences
        match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text or "")
        if match:
            try:
                return json.loads(match.group(1))
            except (json.JSONDecodeError, TypeError):
                pass

        # Try first JSON object
        text = text or ""
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except (json.JSONDecodeError, TypeError):
                pass

        return default
