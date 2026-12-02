from __future__ import annotations

import hashlib
import re
from base64 import urlsafe_b64encode
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from process_flow_api.identity.oidc import OidcProvider
from process_flow_api.main import create_app
from scripts.mock_oidc_server import create_app as create_mock_oidc

LOCAL_API = "http://127.0.0.1:8000"
LOCAL_VIEWER = "http://127.0.0.1:3001"
LOCAL_ISSUER = "http://127.0.0.1:9000"


def _configure(monkeypatch, mode: str, api: str, viewer: str, *, flow: str = "session") -> None:
    for suffix, value in {
        "MODE": mode, "API_ORIGIN": api, "VIEWER_ORIGIN": viewer,
        "FLOW": flow, "CALLBACK_METHOD": "GET",
    }.items():
        monkeypatch.setenv(f"PROCESS_FLOW_AUTH_{suffix}", value)


def _new_api():
    return create_app(db_path=":memory:", analytics_db_path=":memory:")


def _local_client(app, *, base_url: str, peer: str = "127.0.0.1"):
    async def with_peer(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": (peer, 50000)}
        await app(scope, receive, send)

    return TestClient(with_peer, base_url=base_url)


def _open_mock_login(client, provider, *, return_to: str = "/"):
    start = client.get("/api/auth/login", params={"returnTo": return_to}, follow_redirects=False)
    assert start.status_code == 303
    assert "HttpOnly" in start.headers["set-cookie"]
    assert "Path=/api" in start.headers["set-cookie"]
    login = provider.get(start.headers["location"])
    assert login.status_code == 200
    assert login.headers["referrer-policy"] == "same-origin"
    return _login_ticket(login)


def _login_ticket(login):
    ticket = re.search(r'name="ticket" value="([^"]+)"', login.text)
    assert ticket is not None
    return ticket.group(1)


def _submit_mock_login(provider, ticket: str, username: str, password: str, **fields):
    return provider.post(
        "/authorize", data={"username": username, "password": password, "ticket": ticket, **fields},
        headers={"Origin": str(provider.base_url).rstrip("/")},
        follow_redirects=False,
    )


def _sign_in(client, provider, username: str, *, return_to: str = "/"):
    ticket = _open_mock_login(client, provider, return_to=return_to)
    response = _submit_mock_login(provider, ticket, username, "process-flow-test")
    assert response.status_code == 303
    return response.headers["location"]


def test_mock_id_token_includes_account_username(tmp_path):
    client_id = "process-flow-local"
    redirect_uri = LOCAL_API + "/api/auth/callback"
    settings = {
        "issuer": LOCAL_ISSUER, "client_id": client_id, "redirect_uri": redirect_uri,
        "accounts_db": tmp_path / "accounts.db",
    }

    def signed_claims(provider, username, **fields):
        verifier = "v" * 43
        challenge = urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        login = provider.get("/authorize", params={
            "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": "openid profile",
            "state": "test-state", "nonce": "test-nonce", "code_challenge": challenge, "code_challenge_method": "S256",
        })
        login.raise_for_status()
        callback = _submit_mock_login(provider, _login_ticket(login), username, "process-flow-test", **fields)
        assert callback.status_code == 303
        code = parse_qs(urlsplit(callback.headers["location"]).query)["code"][0]
        tokens = provider.post("/token", data={
            "grant_type": "authorization_code", "client_id": client_id, "redirect_uri": redirect_uri,
            "code": code, "code_verifier": verifier,
        })
        tokens.raise_for_status()
        key = jwt.PyJWK.from_dict(provider.get("/jwks").json()["keys"][0]).key
        return jwt.decode(tokens.json()["id_token"], key, algorithms=["RS256"], issuer=LOCAL_ISSUER, audience=client_id)

    with TestClient(create_mock_oidc(**settings), base_url=LOCAL_ISSUER) as provider:
        alice = signed_claims(provider, "Alice")
        assert alice["preferred_username"] == "alice"
        assert alice["sub"] == "synthetic-alice"
        assert alice["name"] == "Alice (test account)"
        registered = signed_claims(provider, "Viewer-Test", intent="register", display_name="Viewer Test")
        assert registered["preferred_username"] == "viewer-test"
        assert registered["name"] == "Viewer Test"

    with TestClient(create_mock_oidc(**settings), base_url=LOCAL_ISSUER) as provider:
        returning = signed_claims(provider, "viewer-test")
        assert returning["preferred_username"] == registered["preferred_username"]
        assert returning["sub"] == registered["sub"]


def test_mock_oidc_login_is_browser_bound_and_sign_out_revokes_session(monkeypatch):
    _configure(monkeypatch, "oidc-dev", LOCAL_API, LOCAL_VIEWER)
    monkeypatch.setenv("PROCESS_FLOW_OIDC_ISSUER", LOCAL_ISSUER)
    monkeypatch.setenv("PROCESS_FLOW_OIDC_CLIENT_ID", "process-flow-local")
    mock = create_mock_oidc(
        issuer=LOCAL_ISSUER, client_id="process-flow-local", redirect_uri=LOCAL_API + "/api/auth/callback",
    )
    monkeypatch.setattr(
        OidcProvider, "_client", staticmethod(lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=mock)))
    )
    app = _new_api()
    with (
        _local_client(app, base_url=LOCAL_API) as browser,
        TestClient(mock, base_url=LOCAL_ISSUER) as provider,
    ):
        other_browser = _local_client(app, base_url=LOCAL_API)
        rejection = browser.get("/api/auth/me", headers={"Origin": LOCAL_VIEWER})
        assert rejection.status_code == 401
        assert rejection.headers["access-control-allow-origin"] == LOCAL_VIEWER
        assert rejection.headers["access-control-allow-credentials"] == "true"
        assert browser.get("/api/health").status_code == 200
        assert browser.get("/api/auth/login", params={"returnTo": "//other.example/"}).status_code == 400
        for method, path in (
            ("GET", "/api/bootstrap"), ("GET", "/api/fixture-export"), ("POST", "/api/reset"),
            ("GET", "/api/process-flows/a"), ("GET", "/api/process-flow-drafts/a"),
            ("GET", "/api/dashboard/jobs"), ("GET", "/api/data-field-reviews"),
            ("POST", "/api/wafer-arrangement/export-gds"),
            ("GET", "/api/preview-sessions/a/snapshots/b/mesh"),
            ("GET", "/api/preview-sessions/a/snapshots/b/section"),
            ("POST", "/api/export-jobs/a/cancel"),
        ):
            assert browser.request(method, path).status_code == 401, path

        callback = _sign_in(browser, provider, "alice", return_to="/flow-editor/?flowId=demo")
        assert other_browser.get(callback, follow_redirects=False).status_code == 400
        signed_in = browser.get(callback, follow_redirects=False)
        assert signed_in.status_code == 303
        assert signed_in.headers["location"] == LOCAL_VIEWER + "/flow-editor/?flowId=demo"
        session_header = next(
            value for value in signed_in.headers.get_list("set-cookie") if value.startswith("process-flow-session=")
        )
        assert "HttpOnly" in session_header
        assert "SameSite=lax" in session_header
        alice = browser.get("/api/auth/me").json()
        assert alice == {"userId": alice["userId"], "displayName": "Alice (test account)", "preferredUsername": "alice",
                         "isSuperManager": True, "canSignOut": True}
        assert alice["userId"].startswith("usr_")
        assert browser.get(callback, follow_redirects=False).status_code == 400
        bootstrap = browser.get("/api/bootstrap")
        assert bootstrap.status_code == 200
        assert bootstrap.headers["cache-control"] == "no-store"
        assert browser.get("/api/dashboard/jobs").status_code == 200
        assert browser.get("/api/docs").status_code == 200
        assert browser.get("/openapi.json").status_code == 200
        assert browser.post("/api/reset", headers={"Origin": "https://untrusted.example"}).status_code == 403
        assert browser.post("/api/wafer-arrangement/preview", headers={"Origin": LOCAL_VIEWER}).status_code == 422
        assert browser.post("/api/auth/logout").status_code == 403

        members = browser.get("/api/super-managers?prefix=b").json()
        bob_path = "/api/super-managers/" + members["candidates"][0]["userId"]
        origin = {"Origin": LOCAL_VIEWER}
        assert browser.put(bob_path, headers=origin).status_code == 204
        assert other_browser.get(_sign_in(other_browser, provider, "bob"), follow_redirects=False).status_code == 303
        assert other_browser.get("/api/auth/me").json()["isSuperManager"]
        assert browser.delete(bob_path, headers=origin).status_code == 204
        assert other_browser.post("/api/reset", headers=origin).status_code == 403
        assert not other_browser.get("/api/auth/me").json()["isSuperManager"]
        assert other_browser.post("/api/auth/logout", headers=origin).status_code == 204

        previous_cookie = browser.cookies["process-flow-session"]
        assert browser.post("/api/auth/logout", headers={"Origin": LOCAL_VIEWER}).status_code == 204
        assert browser.get("/api/auth/me").status_code == 401
        assert other_browser.get(
            "/api/bootstrap", headers={"Cookie": f"process-flow-session={previous_cookie}"},
        ).status_code == 401

        wrong_state = _sign_in(browser, provider, "bob")
        parsed = urlsplit(wrong_state)
        query = parse_qs(parsed.query)
        changed_query = urlencode({"code": query["code"][0], "state": "not-the-login-state"})
        assert browser.get(f"{parsed.path}?{changed_query}", follow_redirects=False).status_code == 400
        assert browser.get(wrong_state, follow_redirects=False).status_code == 400
        assert browser.get("/api/auth/me").status_code == 401

        assert browser.get(_sign_in(browser, provider, "bob"), follow_redirects=False).status_code == 303
        bob = browser.get("/api/auth/me").json()
        assert bob["displayName"] == "Bob (test account)"
        assert bob["userId"] != alice["userId"]
        assert browser.get(_sign_in(browser, provider, "alice"), follow_redirects=False).status_code == 303
        assert browser.get("/api/auth/me").json() == alice


def test_mock_registration_survives_restart_with_same_subject(monkeypatch, tmp_path):
    api_origin = "http://localhost:8000"
    viewer_origin = "http://localhost:3000"
    _configure(monkeypatch, "oidc-dev", api_origin, viewer_origin)
    monkeypatch.setenv("PROCESS_FLOW_OIDC_ISSUER", LOCAL_ISSUER)
    monkeypatch.setenv("PROCESS_FLOW_OIDC_CLIENT_ID", "process-flow-local")
    mock_settings = {
        "issuer": LOCAL_ISSUER, "client_id": "process-flow-local",
        "redirect_uri": api_origin + "/api/auth/callback", "accounts_db": str(tmp_path / "accounts.sqlite3"),
    }
    mock = create_mock_oidc(**mock_settings)
    monkeypatch.setattr(
        OidcProvider, "_client", staticmethod(lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=mock)))
    )
    password = "synthetic-viewer-password"
    with _local_client(_new_api(), base_url=api_origin) as browser:
        with TestClient(mock, base_url=LOCAL_ISSUER) as provider:
            ticket = _open_mock_login(browser, provider)
            registration = _submit_mock_login(
                provider, ticket, "Viewer-Test", password, intent="register", display_name="Viewer Test",
            )
            assert registration.status_code == 303
            callback = browser.get(registration.headers["location"], follow_redirects=False)
            assert callback.status_code == 303
            assert callback.headers["location"] == viewer_origin + "/"
            identity = browser.get("/api/auth/me").json()
            assert identity["displayName"] == "Viewer Test"
            assert browser.post("/api/auth/logout", headers={"Origin": viewer_origin}).status_code == 204

        mock = create_mock_oidc(**mock_settings)
        with TestClient(mock, base_url=LOCAL_ISSUER) as provider:
            ticket = _open_mock_login(browser, provider)
            duplicate = _submit_mock_login(provider, ticket, "viewer-test", password, intent="register")
            assert duplicate.status_code == 409
            assert password not in duplicate.text

            wrong_password = "intentionally-wrong-password"
            rejected = _submit_mock_login(provider, ticket, "viewer-test", wrong_password)
            assert rejected.status_code == 401
            assert wrong_password not in rejected.text
            assert browser.get("/api/auth/me").status_code == 401

            signed_in = _submit_mock_login(provider, ticket, "viewer-test", password)
            assert signed_in.status_code == 303
            assert browser.get(signed_in.headers["location"], follow_redirects=False).status_code == 303
            assert browser.get("/api/auth/me").json() == identity


def test_external_request_adapter_can_be_loaded_without_core_changes(monkeypatch, tmp_path):
    adapter_module = "synthetic_request_identity_adapter"
    (tmp_path / f"{adapter_module}.py").write_text(
        '''from process_flow_api.identity.provider import VerifiedIdentity

class SyntheticAdapter:
    async def authenticate_request(self, request):
        if request.headers.get("Authorization") == "Bearer synthetic-test-credential":
            return VerifiedIdentity("test-issuer", "synthetic-user", "Test User")
        return None

def create_provider():
    return SyntheticAdapter()
''', encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    _configure(monkeypatch, "adapter", "https://api.example.test", "https://app.example.test", flow="request")
    monkeypatch.setenv("PROCESS_FLOW_AUTH_ADAPTER", adapter_module)
    with TestClient(_new_api(), base_url="https://api.example.test") as client:
        assert client.get("/api/auth/me").status_code == 401
        auth = {"Authorization": "Bearer synthetic-test-credential"}
        identity = client.get("/api/auth/me", headers=auth).json()
        assert identity["displayName"] == "Test User"
        assert identity["canSignOut"] is False
        assert client.get("/api/bootstrap", headers=auth).status_code == 200
        assert client.post("/api/auth/logout", headers=auth).status_code == 404


def test_external_browser_adapter_can_use_a_post_callback(monkeypatch, tmp_path):
    adapter_module = "synthetic_post_identity_adapter"
    (tmp_path / f"{adapter_module}.py").write_text(
        '''from urllib.parse import urlencode, parse_qs
from process_flow_api.identity.provider import IdentityProviderError, VerifiedIdentity

class SyntheticAdapter:
    async def begin_login(self, request, *, redirect_uri, state, nonce, code_challenge):
        return "https://identity.example.test/login?" + urlencode({"testState": state})

    async def complete_login(self, request, *, redirect_uri, state, nonce, code_verifier):
        body = parse_qs((await request.body()).decode())
        if body.get("testState") != [state] or body.get("testAssertion") != ["synthetic-test-assertion"]:
            raise IdentityProviderError("Invalid test assertion")
        return VerifiedIdentity("synthetic-company", "employee-test")

def create_provider():
    return SyntheticAdapter()
''', encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    _configure(monkeypatch, "adapter", "https://api.example.test", "https://app.example.test")
    monkeypatch.setenv("PROCESS_FLOW_AUTH_ADAPTER", adapter_module)
    monkeypatch.setenv("PROCESS_FLOW_AUTH_CALLBACK_METHOD", "POST")
    with TestClient(_new_api(), base_url="https://api.example.test") as client:
        login = client.get("/api/auth/login", follow_redirects=False)
        pending_cookie = login.headers["set-cookie"]
        assert pending_cookie.startswith("__Host-process-flow-login=")
        assert all(flag in pending_cookie for flag in ("HttpOnly", "SameSite=none", "Secure", "Path=/"))
        state = parse_qs(urlsplit(login.headers["location"]).query)["testState"][0]
        assert client.get("/api/auth/callback").status_code == 401
        callback = client.post(
            "/api/auth/callback", data={"testState": state, "testAssertion": "synthetic-test-assertion"},
            headers={"Origin": "https://identity.example.test"}, follow_redirects=False,
        )
        assert callback.status_code == 303
        assert callback.headers["location"] == "https://app.example.test/"
        assert client.get("/api/auth/me").json()["canSignOut"] is True


def test_default_api_requires_sign_in_without_environment_configuration(monkeypatch):
    for key in (
        "AUTH_MODE", "AUTH_API_ORIGIN", "AUTH_VIEWER_ORIGIN", "AUTH_FLOW",
        "AUTH_CALLBACK_METHOD", "AUTH_ADAPTER", "OIDC_ISSUER", "OIDC_CLIENT_ID",
    ):
        monkeypatch.delenv(f"PROCESS_FLOW_{key}", raising=False)

    api_origin = "http://localhost:8000"
    app = _new_api()
    with _local_client(app, base_url=api_origin) as client:
        identity = client.get("/api/auth/me", headers={"Origin": "http://localhost:3000"})
        assert identity.status_code == 401
        assert identity.headers["access-control-allow-origin"] == "http://localhost:3000"
        assert client.get("/api/bootstrap").status_code == 401
        assert client.get("/api/dashboard/jobs").status_code == 401
        assert client.get("/api/docs").status_code == 401
        assert client.get("/openapi.json").status_code == 401
        assert client.post("/api/auth/logout").status_code == 401
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health", headers={"Host": "api.example.test"}).status_code == 400
        assert _local_client(app, base_url=api_origin, peer="192.0.2.10").get("/api/health").status_code == 403


def test_enabled_auth_configuration_fails_closed(monkeypatch):
    monkeypatch.setenv("PROCESS_FLOW_AUTH_MODE", "off")
    with pytest.raises(RuntimeError, match="must be oidc-dev or adapter"):
        _new_api()
    _configure(monkeypatch, "adapter", "https://api.example.test", "https://app.example.test")
    monkeypatch.setenv("PROCESS_FLOW_AUTH_ADAPTER", "missing_company_adapter")
    with pytest.raises(RuntimeError, match="Could not load"):
        _new_api()
    _configure(monkeypatch, "oidc-dev", "http://0.0.0.0:8000", LOCAL_VIEWER)
    with pytest.raises(RuntimeError, match="127.0.0.1"):
        _new_api()
    _configure(monkeypatch, "oidc-dev", "http://localhost:8000", LOCAL_VIEWER)
    with pytest.raises(RuntimeError, match="same loopback hostname"):
        _new_api()
