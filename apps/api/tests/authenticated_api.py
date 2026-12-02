"""Business API fixtures that authenticate through the request adapter contract."""

from __future__ import annotations

import os
from typing import Any
from unittest.mock import patch

from fastapi import Request
from fastapi.testclient import TestClient
from starlette.types import ASGIApp

from process_flow_api.identity.provider import ApplicationIdentity, VerifiedIdentity
from process_flow_api.main import create_app

TEST_API_ORIGIN = "https://testserver"
TEST_VIEWER_ORIGIN = "https://viewer.example.test"
TEST_AUTHORIZATION = "Bearer synthetic-test-credential"
SECOND_TEST_AUTHORIZATION = "Bearer synthetic-second-test-credential"

_IDENTITIES = {
    TEST_AUTHORIZATION: VerifiedIdentity("synthetic-test-issuer", "test-user", preferred_username="alice"),
    SECOND_TEST_AUTHORIZATION: VerifiedIdentity("synthetic-test-issuer", "second-test-user", preferred_username="bob"),
}
TEST_USER_ID = ApplicationIdentity.from_verified(_IDENTITIES[TEST_AUTHORIZATION]).user_id
SECOND_TEST_USER_ID = ApplicationIdentity.from_verified(_IDENTITIES[SECOND_TEST_AUTHORIZATION]).user_id


class SyntheticRequestProvider:
    async def authenticate_request(self, request: Request) -> VerifiedIdentity | None:
        return _IDENTITIES.get(request.headers.get("authorization", ""))


def create_provider() -> SyntheticRequestProvider:
    return SyntheticRequestProvider()


def create_authenticated_app(**kwargs: Any):
    with patch.dict(os.environ, {
        "PROCESS_FLOW_INITIAL_SUPER_MANAGER_ID": TEST_USER_ID,
        "PROCESS_FLOW_AUTH_MODE": "adapter",
        "PROCESS_FLOW_AUTH_FLOW": "request",
        "PROCESS_FLOW_AUTH_CALLBACK_METHOD": "GET",
        "PROCESS_FLOW_AUTH_API_ORIGIN": TEST_API_ORIGIN,
        "PROCESS_FLOW_AUTH_VIEWER_ORIGIN": TEST_VIEWER_ORIGIN,
        "PROCESS_FLOW_AUTH_ADAPTER": __name__,
    }):
        return create_app(**kwargs)


class AuthenticatedTestClient(TestClient):
    def __init__(self, app: ASGIApp, **kwargs: Any) -> None:
        super().__init__(app, base_url=TEST_API_ORIGIN, headers={"Authorization": TEST_AUTHORIZATION}, **kwargs)
