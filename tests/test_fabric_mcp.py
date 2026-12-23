import asyncio
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from connectors import fabric_mcp
from connectors.fabric_mcp import FABRIC_SCOPE, FabricMcpClient


ENDPOINT = (
    "https://api.fabric.microsoft.com/v1/mcp/workspaces/workspace"
    "/dataagents/agent/agent"
)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://api.fabric.microsoft.com/agent",
        "https://api.fabric.microsoft.com.evil.example/agent",
        "https://user@api.fabric.microsoft.com/agent",
        "https://api.fabric.microsoft.com/agent?token=secret",
        "https://api.fabric.microsoft.com:8443/agent",
    ],
)
def test_fabric_client_rejects_untrusted_endpoints(endpoint):
    with pytest.raises(ValueError):
        FabricMcpClient(
            endpoint=endpoint, tool_name="sales", timeout=10, user_token="user"
        )


@pytest.mark.asyncio
async def test_fabric_mcp_discovers_schema_and_isolates_user_tokens(monkeypatch):
    server = FastMCP(
        "fabric-test",
        streamable_http_path="/v1/mcp/workspaces/workspace/dataagents/agent/agent",
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )

    @server.tool(name="sales_agent")
    def sales(userQuestion: str) -> str:
        if userQuestion == "fail":
            raise ValueError("private server detail")
        return f"Answer: {userQuestion}"

    app = server.streamable_http_app()
    seen_headers = []

    async def capture(scope, receive, send):
        if scope["type"] == "http":
            seen_headers.append(dict(scope["headers"]).get(b"authorization"))
        await app(scope, receive, send)

    real_http_client = httpx.AsyncClient

    def http_client(**kwargs):
        return real_http_client(transport=httpx.ASGITransport(app=capture), **kwargs)

    exchange = AsyncMock(side_effect=lambda token, scope, **_: f"fabric-{token}")
    monkeypatch.setattr(fabric_mcp.httpx, "AsyncClient", http_client)
    monkeypatch.setattr(fabric_mcp, "acquire_obo_token", exchange)

    async with app.router.lifespan_context(app):
        answers = await asyncio.gather(
            *(
                FabricMcpClient(
                    endpoint=ENDPOINT,
                    tool_name="sales_agent",
                    timeout=10,
                    user_token=user,
                ).ask("sales?")
                for user in ("one", "two")
            )
        )
        failed_client = FabricMcpClient(
            endpoint=ENDPOINT,
            tool_name="sales_agent",
            timeout=10,
            user_token="one",
        )
        with pytest.raises(RuntimeError, match="Fabric Data Agent request failed"):
            await failed_client.as_tool().invoke(question="fail")
        assert failed_client.failed
        missing_client = FabricMcpClient(
            endpoint=ENDPOINT,
            tool_name="missing",
            timeout=10,
            user_token="one",
        )
        with pytest.raises(RuntimeError, match="Fabric Data Agent request failed"):
            await missing_client.as_tool().invoke(question="sales?")

    assert answers == ["Answer: sales?", "Answer: sales?"]
    assert set(seen_headers) == {b"Bearer fabric-one", b"Bearer fabric-two"}
    assert exchange.await_count == 4
    for call in exchange.await_args_list:
        assert call.args[1] == FABRIC_SCOPE
        assert call.kwargs["allow_anonymous"] is False


@pytest.mark.asyncio
async def test_fabric_tool_failure_is_recorded_without_exposing_details(monkeypatch):
    client = FabricMcpClient(
        endpoint=ENDPOINT, tool_name="sales", timeout=10, user_token="user"
    )
    monkeypatch.setattr(
        client, "ask", AsyncMock(side_effect=RuntimeError("sensitive detail"))
    )
    tool = client.as_tool()

    with pytest.raises(RuntimeError, match="Fabric Data Agent request failed"):
        await tool.invoke(question="sales?")
    assert client.failed


@pytest.mark.asyncio
async def test_fabric_obo_failure_does_not_open_mcp_connection(monkeypatch):
    client = FabricMcpClient(
        endpoint=ENDPOINT, tool_name="sales", timeout=10, user_token="user"
    )
    monkeypatch.setattr(fabric_mcp, "acquire_obo_token", AsyncMock(return_value=None))
    connect = MagicMock()
    monkeypatch.setattr(fabric_mcp, "streamable_http_client", connect)

    with pytest.raises(RuntimeError, match="token acquisition failed"):
        await client.ask("sales?")
    connect.assert_not_called()
