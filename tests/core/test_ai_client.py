import pytest
from unittest.mock import patch, MagicMock, AsyncMock

from src.core.ai_client import AIClient, BudgetExceededError


def test_ai_client_init():
    client = AIClient(
        model="claude-sonnet-4-5",
        fast_model="claude-haiku-4-5",
        premium_model="claude-opus-4-5",
        api_base="https://api.tuningengines.com/v1",
    )
    assert client.model == "claude-sonnet-4-5"
    assert client.fast_model == "claude-haiku-4-5"
    assert client.premium_model == "claude-opus-4-5"
    assert client.api_base == "https://api.tuningengines.com/v1"


def test_ai_client_tier_to_model():
    client = AIClient(model="sonnet", fast_model="haiku", premium_model="opus")
    assert client._tier_to_model("standard") == "sonnet"
    assert client._tier_to_model("fast") == "haiku"
    assert client._tier_to_model("premium") == "opus"
    assert client._tier_to_model("unknown") == "sonnet"  # fallback to standard


@pytest.mark.asyncio
async def test_ai_client_complete():
    client = AIClient(model="claude-sonnet-4-5")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content='{"result": "test"}'))]
    mock_response.usage = MagicMock(prompt_tokens=100, completion_tokens=50)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response):
        result = await client.complete(
            messages=[{"role": "user", "content": "Hello"}],
        )
        assert result == '{"result": "test"}'
        assert client.total_input_tokens == 100
        assert client.total_output_tokens == 50


@pytest.mark.asyncio
async def test_ai_client_tier_routing():
    """Calling with tier='fast' uses the fast model."""
    client = AIClient(model="sonnet", fast_model="haiku", premium_model="opus")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="ok"))]
    mock_response.usage = MagicMock(prompt_tokens=10, completion_tokens=5)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock_call:
        await client.complete(messages=[{"role": "user", "content": "test"}], tier="fast")
        call_kwargs = mock_call.call_args[1]
        assert call_kwargs["model"] == "haiku"


@pytest.mark.asyncio
async def test_ai_client_passes_api_base():
    """Configured OpenAI-compatible endpoint is passed through to LiteLLM."""
    client = AIClient(model="openai/gpt-5.4-mini", api_base="https://api.tuningengines.com/v1")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="ok"))]
    mock_response.usage = MagicMock(prompt_tokens=10, completion_tokens=5)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock_call:
        await client.complete(messages=[{"role": "user", "content": "test"}])
        call_kwargs = mock_call.call_args[1]
        assert call_kwargs["api_base"] == "https://api.tuningengines.com/v1"


@pytest.mark.asyncio
async def test_ai_client_budget_exceeded():
    """Raises BudgetExceededError when cumulative cost exceeds limit."""
    client = AIClient(model="claude-sonnet-4-5", budget_limit=0.001)
    client._cumulative_cost = 0.002  # Already over budget

    with pytest.raises(BudgetExceededError, match="[Bb]udget"):
        await client.complete(messages=[{"role": "user", "content": "Hello"}])


@pytest.mark.asyncio
async def test_ai_client_with_vision():
    """Images are injected as OpenAI-format image_url blocks."""
    client = AIClient(model="claude-sonnet-4-5")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="I see a button"))]
    mock_response.usage = MagicMock(prompt_tokens=200, completion_tokens=30)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock_call:
        await client.complete(
            messages=[{"role": "user", "content": "Describe this"}],
            images=[b"fake_screenshot"],
        )
        call_kwargs = mock_call.call_args[1]
        content = call_kwargs["messages"][-1]["content"]
        # Should be a list with image_url block + text block
        assert isinstance(content, list)
        assert any(block.get("type") == "image_url" for block in content)


def test_ai_client_cost_summary():
    client = AIClient(model="test")
    client.total_input_tokens = 500
    client.total_output_tokens = 200
    client._cumulative_cost = 0.05
    summary = client.cost_summary
    assert summary["total_input_tokens"] == 500
    assert summary["total_output_tokens"] == 200
    assert summary["total_cost_usd"] == 0.05
