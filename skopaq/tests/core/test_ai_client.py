import pytest
from unittest.mock import patch, MagicMock, AsyncMock

from src.core.ai_client import AIClient, BudgetExceededError


def test_ai_client_init():
    client = AIClient(model="claude-sonnet-4-5", fast_model="claude-haiku-4-5", premium_model="claude-opus-4-5")
    assert client.model == "claude-sonnet-4-5"
    assert client.fast_model == "claude-haiku-4-5"
    assert client.premium_model == "claude-opus-4-5"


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


def test_is_anthropic_model():
    assert AIClient._is_anthropic_model("claude-sonnet-4-5") is True
    assert AIClient._is_anthropic_model("claude-haiku-4-5") is True
    assert AIClient._is_anthropic_model("anthropic/claude-opus-4-5") is True
    assert AIClient._is_anthropic_model("gpt-4o") is False
    assert AIClient._is_anthropic_model("gemini-pro") is False
    assert AIClient._is_anthropic_model("ollama/llama3") is False


@pytest.mark.asyncio
async def test_prompt_caching_anthropic_model():
    """System prompt gets cache_control when model is Anthropic."""
    client = AIClient(model="claude-sonnet-4-5")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="ok"))]
    mock_response.usage = MagicMock(
        prompt_tokens=100, completion_tokens=10,
        cache_read_input_tokens=80, cache_creation_input_tokens=0,
    )

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock_call:
        await client.complete(
            messages=[{"role": "user", "content": "test"}],
            system="You are a testing agent.",
        )
        call_kwargs = mock_call.call_args[1]
        system_msg = call_kwargs["messages"][0]
        assert system_msg["role"] == "system"
        # Content should be a list with cache_control
        assert isinstance(system_msg["content"], list)
        assert system_msg["content"][0]["cache_control"] == {"type": "ephemeral"}
        assert system_msg["content"][0]["text"] == "You are a testing agent."

    # Cache read tokens tracked
    assert client.total_cache_read_tokens == 80


@pytest.mark.asyncio
async def test_prompt_caching_non_anthropic_model():
    """Non-Anthropic models get plain system prompt (no cache_control)."""
    client = AIClient(model="gpt-4o")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="ok"))]
    mock_response.usage = MagicMock(prompt_tokens=50, completion_tokens=10)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock_call:
        await client.complete(
            messages=[{"role": "user", "content": "test"}],
            system="You are a testing agent.",
        )
        call_kwargs = mock_call.call_args[1]
        system_msg = call_kwargs["messages"][0]
        # Plain string content, no cache_control
        assert system_msg["content"] == "You are a testing agent."


@pytest.mark.asyncio
async def test_prompt_caching_disabled():
    """cache_system_prompt=False sends plain system even for Anthropic."""
    client = AIClient(model="claude-sonnet-4-5")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="ok"))]
    mock_response.usage = MagicMock(prompt_tokens=50, completion_tokens=10)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock_call:
        await client.complete(
            messages=[{"role": "user", "content": "test"}],
            system="You are a testing agent.",
            cache_system_prompt=False,
        )
        call_kwargs = mock_call.call_args[1]
        system_msg = call_kwargs["messages"][0]
        assert system_msg["content"] == "You are a testing agent."


def test_cost_summary_includes_cache_tokens():
    client = AIClient(model="claude-sonnet-4-5")
    client.total_input_tokens = 1000
    client.total_output_tokens = 200
    client.total_cache_read_tokens = 800
    client.total_cache_creation_tokens = 200
    client._cumulative_cost = 0.01
    summary = client.cost_summary
    assert summary["cache_read_tokens"] == 800
    assert summary["cache_creation_tokens"] == 200
