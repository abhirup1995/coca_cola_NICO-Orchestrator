"""Request-scoped delegated access to a Fabric Data Agent MCP tool."""

import asyncio
import logging
from typing import Any
from urllib.parse import urlsplit

import httpx
from agent_framework import AIFunction, ai_function
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from connectors.search import acquire_obo_token

logger = logging.getLogger(__name__)

FABRIC_SCOPE = "https://api.fabric.microsoft.com/.default"


class FabricMcpClient:
    def __init__(
        self, *, endpoint: str, tool_name: str, timeout: int, user_token: str | None
    ) -> None:
        parsed = urlsplit(endpoint.strip())
        if (
            parsed.scheme != "https"
            or parsed.hostname != "api.fabric.microsoft.com"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
            or parsed.query
            or parsed.fragment
            or not parsed.path
        ):
            raise ValueError("FABRIC_MCP_URL must be an HTTPS Fabric MCP endpoint")
        if not tool_name.strip():
            raise ValueError("FABRIC_MCP_TOOL_NAME is required")
        if timeout <= 0:
            raise ValueError("FABRIC_MCP_TIMEOUT_SECONDS must be greater than zero")
        if not user_token:
            raise ValueError("A delegated user token is required for Fabric")
        self.endpoint = endpoint.strip()
        self.tool_name = tool_name.strip()
        self.timeout = timeout
        self.user_token = user_token
        self.failed = False

    def as_tool(self) -> AIFunction[Any, str]:
        async def ask_fabric_data_agent(question: str) -> str:
            try:
                return await self.ask(question)
            except Exception as exc:
                self.failed = True
                logger.error("Fabric Data Agent tool failed: %s", type(exc).__name__)
                raise RuntimeError("Fabric Data Agent request failed") from None

        return ai_function(
            ask_fabric_data_agent,
            name="ask_fabric_data_agent",
            description=(
                "Ask the configured Microsoft Fabric Data Agent a natural-language "
                "question about its business data."
            ),
        )

    async def ask(self, question: str) -> str:
        question = question.strip()
        if not question or len(question) > 4000:
            raise ValueError("Fabric question must contain 1 to 4000 characters")

        async with asyncio.timeout(self.timeout):
            token = await acquire_obo_token(
                self.user_token, FABRIC_SCOPE, allow_anonymous=False
            )
            if not token:
                raise RuntimeError("Fabric delegated token acquisition failed")
            async with httpx.AsyncClient(
                headers={"Authorization": f"Bearer {token}"},
                timeout=httpx.Timeout(float(self.timeout)),
                follow_redirects=False,
            ) as http_client:
                async with streamable_http_client(
                    self.endpoint, http_client=http_client
                ) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        tools = await session.list_tools()
                        matches = [
                            tool for tool in tools.tools if tool.name == self.tool_name
                        ]
                        if len(matches) != 1:
                            logger.warning("Configured Fabric MCP tool is unavailable")
                            raise RuntimeError("Configured Fabric tool is unavailable")
                        schema = matches[0].inputSchema
                        properties = schema.get("properties", {})
                        if (
                            not isinstance(properties, dict)
                            or len(properties) != 1
                        ):
                            logger.warning("Fabric MCP tool has an unsupported input schema")
                            raise RuntimeError("Unsupported Fabric tool input schema")
                        argument, definition = next(iter(properties.items()))
                        if (
                            not isinstance(definition, dict)
                            or definition.get("type") != "string"
                        ):
                            logger.warning("Fabric MCP tool has an unsupported input schema")
                            raise RuntimeError("Unsupported Fabric tool input schema")
                        result = await session.call_tool(
                            self.tool_name, arguments={argument: question}
                        )
                        if result.isError:
                            logger.warning("Fabric MCP tool returned an error")
                            raise RuntimeError("Fabric Data Agent returned an error")
                        answers = [
                            item.text for item in result.content if item.type == "text"
                        ]
                        if not answers or not any(text.strip() for text in answers):
                            logger.warning("Fabric MCP tool returned no text")
                            raise RuntimeError("Fabric Data Agent returned no text")
                        return "\n".join(answers)
