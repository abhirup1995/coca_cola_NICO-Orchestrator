from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException, Request

from schemas import OrchestratorRequest


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("authorization", "claims", "status"),
    [
        (None, {}, 401),
        ("Bearer token", {"oid": "user", "scopes": []}, 403),
        (
            "Bearer token",
            {"oid": "user", "scopes": ["access_as_user"], "tenant_id": "tenant"},
            403,
        ),
    ],
)
async def test_fabric_mode_rejects_missing_delegated_claims(
    patch_dependencies, mock_config, authorization, claims, status
):
    import main

    original_get = mock_config.get.side_effect

    def get_value(key, default=None, type=str):
        values = {
            "AGENT_STRATEGY": "maf_lite",
            "FABRIC_MCP_ENABLED": True,
            "OAUTH_AZURE_AD_TENANT_ID": "tenant",
            "OAUTH_AZURE_AD_CLIENT_ID": "client",
        }
        return values[key] if key in values else original_get(key, default, type)

    mock_config.get.side_effect = get_value
    request = Request({"type": "http", "method": "POST", "path": "/orchestrator", "headers": []})
    with (
        patch.object(main, "cfg", mock_config),
        patch.object(main, "validate_access_token", new=AsyncMock(return_value=claims)),
        patch.object(main.Orchestrator, "create", new=AsyncMock()) as create,
    ):
        with pytest.raises(HTTPException) as error:
            await main.orchestrator_endpoint(
                request=request,
                body=OrchestratorRequest(ask="sales?"),
                authorization=authorization,
            )
    assert error.value.status_code == status
    create.assert_not_awaited()


@pytest.mark.asyncio
async def test_fabric_mode_accepts_verified_delegated_user(
    patch_dependencies, mock_config
):
    import main

    original_get = mock_config.get.side_effect

    def get_value(key, default=None, type=str):
        values = {
            "AGENT_STRATEGY": "maf_lite",
            "FABRIC_MCP_ENABLED": True,
            "OAUTH_AZURE_AD_TENANT_ID": "tenant",
            "OAUTH_AZURE_AD_CLIENT_ID": "client",
        }
        return values[key] if key in values else original_get(key, default, type)

    mock_config.get.side_effect = get_value
    claims = {
        "oid": "user",
        "scopes": ["access_as_user"],
        "tenant_id": "tenant",
        "issued_at": 100,
        "expires_at": 200,
    }
    async def stream_response(ask, question_id):
        yield "conversation-id "
        raise RuntimeError("private internal error")

    orchestrator = MagicMock()
    orchestrator.stream_response = stream_response
    request = Request({"type": "http", "method": "POST", "path": "/orchestrator", "headers": []})
    with (
        patch.object(main, "cfg", mock_config),
        patch.object(main, "validate_access_token", new=AsyncMock(return_value=claims)),
        patch.object(main.Orchestrator, "create", new=AsyncMock(return_value=orchestrator)) as create,
    ):
        response = await main.orchestrator_endpoint(
            request=request,
            body=OrchestratorRequest(ask="sales?"),
            authorization="Bearer token",
        )
    assert response.media_type == "text/event-stream"
    assert create.await_args.kwargs["request_access_token"] == "token"
    chunks = [chunk async for chunk in response.body_iterator]
    assert chunks == [
        "conversation-id ",
        "event: error\ndata: An internal server error occurred.\n\n",
    ]
