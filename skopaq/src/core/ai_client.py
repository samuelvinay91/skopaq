"""Direct Anthropic SDK wrapper — single provider, no routing."""
import base64

import anthropic
import structlog

logger = structlog.get_logger()


class AIClient:
    """Simple Anthropic API client with vision support."""

    def __init__(self, api_key: str, model: str = "claude-sonnet-4-5"):
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    async def complete(
        self,
        messages: list[dict],
        *,
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        images: list[bytes] | None = None,
        json_mode: bool = False,
    ) -> str:
        """Send a completion request to Anthropic. Returns the text content."""
        model = model or self.model
        kwargs: dict = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if system:
            kwargs["system"] = system

        if images:
            messages = self._inject_images(messages, images)

        kwargs["messages"] = messages

        response = self.client.messages.create(**kwargs)

        self.total_input_tokens += response.usage.input_tokens
        self.total_output_tokens += response.usage.output_tokens

        text = response.content[0].text
        logger.debug(
            "ai_complete",
            model=model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        return text

    def _inject_images(self, messages: list[dict], images: list[bytes]) -> list[dict]:
        """Add base64-encoded images to the last user message."""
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
            content.insert(0, {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": base64.b64encode(img).decode(),
                },
            })

        messages[last_user] = {**messages[last_user], "content": content}
        return messages

    @property
    def cost_summary(self) -> dict:
        return {
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
        }
