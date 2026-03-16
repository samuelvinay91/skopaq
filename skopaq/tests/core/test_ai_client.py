import pytest
from unittest.mock import patch, MagicMock
from src.core.ai_client import AIClient


def test_ai_client_init():
    with patch("src.core.ai_client.anthropic.Anthropic"):
        client = AIClient(api_key="sk-ant-test")
        assert client.model == "claude-sonnet-4-5"


@pytest.mark.asyncio
async def test_ai_client_complete():
    mock_anthropic = MagicMock()
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text='{"result": "test"}')]
    mock_response.usage = MagicMock(input_tokens=100, output_tokens=50)
    mock_anthropic.messages.create.return_value = mock_response

    with patch("src.core.ai_client.anthropic.Anthropic", return_value=mock_anthropic):
        client = AIClient(api_key="sk-ant-test")
        result = await client.complete(
            messages=[{"role": "user", "content": "Hello"}],
        )
        assert result == '{"result": "test"}'
        assert client.total_input_tokens == 100
        assert client.total_output_tokens == 50


@pytest.mark.asyncio
async def test_ai_client_with_vision():
    mock_anthropic = MagicMock()
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text="I see a button")]
    mock_response.usage = MagicMock(input_tokens=200, output_tokens=30)
    mock_anthropic.messages.create.return_value = mock_response

    with patch("src.core.ai_client.anthropic.Anthropic", return_value=mock_anthropic):
        client = AIClient(api_key="sk-ant-test")
        result = await client.complete(
            messages=[{"role": "user", "content": "Describe this"}],
            images=[b"fake_screenshot"],
        )
        call_args = mock_anthropic.messages.create.call_args
        content = call_args[1]["messages"][0]["content"]
        # Should have image block + text block
        assert any(block["type"] == "image" for block in content)
        assert any(block["type"] == "text" for block in content)


def test_inject_images_no_user_message():
    with patch("src.core.ai_client.anthropic.Anthropic"):
        client = AIClient(api_key="sk-ant-test")
        messages = [{"role": "assistant", "content": "Hi"}]
        result = client._inject_images(messages, [b"img"])
        # Should return unchanged since no user message
        assert result == messages
