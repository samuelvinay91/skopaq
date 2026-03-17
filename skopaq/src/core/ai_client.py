"""Multi-model AI client via LiteLLM — supports any provider."""
import base64

import litellm
import structlog

logger = structlog.get_logger()


class BudgetExceededError(Exception):
    """Raised when cumulative API cost exceeds the configured budget limit."""


class AIClient:
    """LiteLLM-based client with tiered model routing and budget tracking."""

    def __init__(
        self,
        model: str = "claude-sonnet-4-5",
        fast_model: str | None = None,
        premium_model: str | None = None,
        budget_limit: float | None = None,
    ):
        self.model = model
        self.fast_model = fast_model or model
        self.premium_model = premium_model or model
        self.budget_limit = budget_limit
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cache_read_tokens = 0
        self.total_cache_creation_tokens = 0
        self._cumulative_cost = 0.0

    def _tier_to_model(self, tier: str) -> str:
        """Resolve a tier name to a model identifier."""
        return {
            "fast": self.fast_model,
            "standard": self.model,
            "premium": self.premium_model,
        }.get(tier, self.model)

    async def complete(
        self,
        messages: list[dict],
        *,
        system: str | None = None,
        model: str | None = None,
        tier: str = "standard",
        max_tokens: int = 4096,
        temperature: float = 0.0,
        images: list[bytes] | None = None,
        json_mode: bool = False,
        cache_system_prompt: bool = True,
    ) -> str:
        """Send a completion request via LiteLLM. Returns the text content.

        When *cache_system_prompt* is ``True`` (the default) and the resolved
        model is an Anthropic model, the system prompt is sent with Anthropic's
        ``cache_control`` header.  This gives a 90 % input-token discount on
        subsequent calls that share the same system prompt within the 5-minute
        cache TTL.
        """
        # Budget check
        if self.budget_limit and self._cumulative_cost >= self.budget_limit:
            raise BudgetExceededError(
                f"Budget exceeded: ${self._cumulative_cost:.4f} >= ${self.budget_limit:.2f}"
            )

        resolved_model = model or self._tier_to_model(tier)

        # Build messages with optional system prompt
        full_messages = []
        if system:
            if cache_system_prompt and self._is_anthropic_model(resolved_model):
                full_messages.append({
                    "role": "system",
                    "content": [
                        {
                            "type": "text",
                            "text": system,
                            "cache_control": {"type": "ephemeral"},
                        }
                    ],
                })
            else:
                full_messages.append({"role": "system", "content": system})

        if images:
            messages = self._inject_images(messages, images)

        full_messages.extend(messages)

        kwargs: dict = {
            "model": resolved_model,
            "messages": full_messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        response = await litellm.acompletion(**kwargs)

        # Track usage
        usage = response.usage
        self.total_input_tokens += usage.prompt_tokens
        self.total_output_tokens += usage.completion_tokens

        # Track cache hits (Anthropic returns these in usage)
        cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
        cache_creation = getattr(usage, "cache_creation_input_tokens", 0) or 0
        self.total_cache_read_tokens += cache_read
        self.total_cache_creation_tokens += cache_creation

        # Track cost
        try:
            cost = litellm.completion_cost(completion_response=response)
            self._cumulative_cost += cost
        except Exception:
            pass  # Cost data not available for all providers

        text = response.choices[0].message.content
        log_kwargs: dict = {
            "model": resolved_model,
            "tier": tier,
            "input_tokens": usage.prompt_tokens,
            "output_tokens": usage.completion_tokens,
            "cumulative_cost": f"${self._cumulative_cost:.4f}",
        }
        if cache_read:
            log_kwargs["cache_read_tokens"] = cache_read
        if cache_creation:
            log_kwargs["cache_creation_tokens"] = cache_creation
        logger.debug("ai_complete", **log_kwargs)
        return text

    def _inject_images(self, messages: list[dict], images: list[bytes]) -> list[dict]:
        """Add base64-encoded images to the last user message (OpenAI format)."""
        messages = [m.copy() for m in messages]
        last_user = None
        for i in range(len(messages) - 1, -1, -1):
            if messages[i]["role"] == "user":
                last_user = i
                break

        if last_user is None:
            return messages

        content = messages[last_user].get("content", "")
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]

        for img in images:
            b64 = base64.b64encode(img).decode()
            content.insert(0, {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64}"},
            })

        messages[last_user] = {**messages[last_user], "content": content}
        return messages

    @staticmethod
    def _is_anthropic_model(model: str) -> bool:
        """Check if the model ID targets Anthropic (supports prompt caching)."""
        return any(
            kw in model.lower()
            for kw in ("claude", "anthropic")
        )

    @property
    def cost_summary(self) -> dict:
        summary: dict = {
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_cost_usd": self._cumulative_cost,
        }
        if self.total_cache_read_tokens or self.total_cache_creation_tokens:
            summary["cache_read_tokens"] = self.total_cache_read_tokens
            summary["cache_creation_tokens"] = self.total_cache_creation_tokens
        return summary
