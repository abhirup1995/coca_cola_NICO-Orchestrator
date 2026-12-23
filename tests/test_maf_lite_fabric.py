import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from agent_framework import Context, ContextProvider
from openai import AsyncAzureOpenAI

from connectors.fabric_mcp import FabricMcpClient
from strategies.maf_lite_strategy import MafLiteStrategy


class Memory(ContextProvider):
    def has_minimum_context(self):
        return False

    async def invoking(self, messages, **kwargs):
        return Context()

    async def invoked(self, *args, **kwargs):
        pass


def _chunk(delta, finish_reason=None):
    return {
        "id": "test-response",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "test-model",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }


def _stream(*chunks):
    return "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"


@pytest.mark.parametrize("mode", ["no_tool", "tool", "tool_failure", "invalid_arguments"])
@pytest.mark.asyncio
async def test_fabric_mode_model_selects_tool_and_skips_retrieval(
    patch_dependencies, mock_config, mode
):
    requests = []
    tool_chunk = _chunk({
        "role": "assistant",
        "tool_calls": [{
            "index": 0,
            "id": "call-1",
            "type": "function",
            "function": {
                "name": "ask_fabric_data_agent",
                "arguments": (
                    '{"question":42}'
                    if mode == "invalid_arguments"
                    else '{"question":"Sales in 2025?"}'
                ),
            },
        }],
    })
    answer_chunk = _chunk({"role": "assistant", "content": "The answer."})

    async def respond(request):
        requests.append(json.loads(request.content))
        if mode != "no_tool" and len(requests) == 1:
            body = _stream(tool_chunk, _chunk({}, "tool_calls"))
        else:
            body = _stream(answer_chunk, _chunk({}, "stop"))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    oai = AsyncAzureOpenAI(
        api_key="test-key",
        api_version="2025-04-01-preview",
        azure_endpoint="https://example.openai.azure.com",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
    )
    original_get = mock_config.get.side_effect

    def get_config(key, default=None, type=str):
        values = {
            "FABRIC_MCP_ENABLED": True,
            "FABRIC_MCP_URL": "https://api.fabric.microsoft.com/v1/mcp/agent",
            "FABRIC_MCP_TOOL_NAME": "sales_agent",
        }
        return values[key] if key in values else original_get(key, default, type)

    mock_config.get.side_effect = get_config
    with patch("strategies.maf_lite_strategy.get_config", return_value=mock_config):
        strategy = MafLiteStrategy()
    strategy.conversation = {"messages": []}
    strategy.request_access_token = "user-token"
    strategy._user_memory = Memory()
    strategy._chat_client = MagicMock(_client=oai)
    strategy._read_prompt = AsyncMock(return_value="Use the Fabric tool if needed.")
    strategy._create_search_provider = AsyncMock()
    strategy._classify_intent = AsyncMock()
    strategy._post_flow_cleanup = AsyncMock()

    ask_mock = AsyncMock(
        side_effect=RuntimeError("private failure") if mode == "tool_failure" else None,
        return_value="Sales: 100",
    )
    with patch.object(FabricMcpClient, "ask", new=ask_mock):
        if mode in {"tool_failure", "invalid_arguments"}:
            with pytest.raises(RuntimeError, match="Fabric-enabled agent request failed"):
                _ = [chunk async for chunk in strategy.initiate_agent_flow("Hello or sales?")]
        else:
            chunks = [chunk async for chunk in strategy.initiate_agent_flow("Hello or sales?")]

    await oai.close()
    assert requests[0]["tools"][0]["function"]["name"] == "ask_fabric_data_agent"
    assert ask_mock.await_count == int(mode in {"tool", "tool_failure"})
    strategy._create_search_provider.assert_not_awaited()
    strategy._classify_intent.assert_not_awaited()
    if mode in {"tool_failure", "invalid_arguments"}:
        assert strategy.conversation["messages"] == []
    else:
        assert "".join(chunks) == "The answer."
        assert strategy.conversation["messages"][-1]["text"] == "The answer."


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["cancelled", "empty_prompt"])
async def test_fabric_mode_closes_client_on_early_exit(
    patch_dependencies, mock_config, failure
):
    with patch("strategies.maf_lite_strategy.get_config", return_value=mock_config):
        strategy = MafLiteStrategy()
    strategy.fabric_mcp_enabled = True
    strategy.conversation = {"messages": []}
    strategy.request_access_token = "user-token"
    strategy._user_memory = Memory()
    strategy._chat_client = MagicMock()
    strategy._chat_client._client.close = AsyncMock()
    strategy._read_prompt = (
        AsyncMock(side_effect=asyncio.CancelledError())
        if failure == "cancelled"
        else AsyncMock(return_value="")
    )

    original_get = mock_config.get.side_effect

    def get_value(key, default=None, type=str):
        values = {
            "FABRIC_MCP_URL": "https://api.fabric.microsoft.com/v1/mcp/agent",
            "FABRIC_MCP_TOOL_NAME": "sales_agent",
        }
        return values[key] if key in values else original_get(key, default, type)

    mock_config.get.side_effect = get_value
    with patch("strategies.maf_lite_strategy.AzureOpenAIChatClient"):
        error = asyncio.CancelledError if failure == "cancelled" else RuntimeError
        with pytest.raises(error):
            _ = [chunk async for chunk in strategy.initiate_agent_flow("hello")]
    strategy._chat_client._client.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_fabric_mode_closes_client_after_profile_save(patch_dependencies, mock_config):
    with patch("strategies.maf_lite_strategy.get_config", return_value=mock_config):
        strategy = MafLiteStrategy()
    strategy.fabric_mcp_enabled = True
    strategy._chat_client = MagicMock()
    strategy._chat_client._client.close = AsyncMock()
    strategy._user_memory = MagicMock()
    strategy._user_memory.flush = AsyncMock()
    strategy._save_user_profile = AsyncMock()

    await strategy._post_flow_cleanup("user")

    strategy._user_memory.flush.assert_awaited_once()
    strategy._save_user_profile.assert_awaited_once()
    strategy._chat_client._client.close.assert_awaited_once()
