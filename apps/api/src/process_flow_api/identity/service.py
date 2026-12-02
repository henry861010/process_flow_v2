from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from importlib import import_module
from typing import Generic, Literal, TypeVar, cast
from urllib.parse import urlsplit

from fastapi import Request, Response

from .provider import (
    ApplicationIdentity,
    BrowserIdentityProvider,
    IdentityProviderError,
    RequestIdentityProvider,
)

CALLBACK_PATH = "/api/auth/callback"
LOGIN_LIFETIME = 600
SESSION_LIFETIME = 8 * 60 * 60
DEV_HOSTS = {"127.0.0.1", "localhost"}
DEV_API_ORIGIN = "http://localhost:8000"
DEV_VIEWER_ORIGIN = "http://localhost:3000"
T = TypeVar("T")


def _origin(variable: str, *, local: bool, default: str = "") -> str:
    value = os.environ.get(variable, default)
    try:
        url = urlsplit(value)
        port = url.port
        host = url.hostname
        if (
            not host or url.username is not None or url.password is not None
            or url.path or url.query or url.fragment or port == 0
            or value != f"{url.scheme}://{url.netloc}"
            or any(not 33 <= ord(character) <= 126 or character == "\\" for character in value)
            or (local and (url.scheme != "http" or host not in DEV_HOSTS))
            or (not local and url.scheme != "https")
        ):
            raise ValueError
    except ValueError:
        required = "an HTTP origin on localhost or 127.0.0.1" if local else "an HTTPS origin"
        raise RuntimeError(f"{variable} must be {required} without a path") from None
    host = f"[{host}]" if ":" in host else host
    default_port = 80 if local else 443
    return f"{url.scheme}://{host}" if port in (None, default_port) else f"{url.scheme}://{host}:{port}"


@dataclass(frozen=True)
class IdentitySettings:
    mode: Literal["oidc-dev", "adapter"]
    flow: Literal["session", "request"]
    api_origin: str
    viewer_origin: str
    adapter_module: str
    callback_method: str = "GET"

    @classmethod
    def from_environment(cls) -> IdentitySettings:
        mode = os.environ.get("PROCESS_FLOW_AUTH_MODE", "oidc-dev")
        if mode not in ("oidc-dev", "adapter"):
            raise RuntimeError("PROCESS_FLOW_AUTH_MODE must be oidc-dev or adapter")
        local = mode == "oidc-dev"
        flow = os.environ.get("PROCESS_FLOW_AUTH_FLOW", "session")
        callback_method = os.environ.get("PROCESS_FLOW_AUTH_CALLBACK_METHOD", "GET")
        if flow not in ("session", "request") or (local and flow != "session"):
            raise RuntimeError("Invalid PROCESS_FLOW_AUTH_FLOW for the configured mode")
        if callback_method not in ("GET", "POST") or (local and callback_method != "GET"):
            raise RuntimeError("Invalid PROCESS_FLOW_AUTH_CALLBACK_METHOD for the configured mode")
        module = "process_flow_api.identity.oidc" if local else os.environ.get("PROCESS_FLOW_AUTH_ADAPTER", "")
        if not module:
            raise RuntimeError("PROCESS_FLOW_AUTH_ADAPTER must name the internal adapter module")
        api_origin = _origin("PROCESS_FLOW_AUTH_API_ORIGIN", local=local, default=DEV_API_ORIGIN if local else "")
        viewer_origin = _origin(
            "PROCESS_FLOW_AUTH_VIEWER_ORIGIN", local=local, default=DEV_VIEWER_ORIGIN if local else "",
        )
        if local and urlsplit(api_origin).hostname != urlsplit(viewer_origin).hostname:
            raise RuntimeError("The development API and Viewer origins must use the same loopback hostname")
        return cls(
            mode=mode, flow=flow, adapter_module=module, callback_method=callback_method,
            api_origin=api_origin, viewer_origin=viewer_origin,
        )

    @property
    def secure_cookies(self) -> bool:
        return self.mode != "oidc-dev"

    @property
    def redirect_uri(self) -> str:
        return f"{self.api_origin}{CALLBACK_PATH}"


@dataclass(frozen=True)
class PendingLogin:
    state: str
    nonce: str
    code_verifier: str
    return_to: str

    @property
    def code_challenge(self) -> str:
        digest = hashlib.sha256(self.code_verifier.encode("ascii")).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class ExpiringTokens(Generic[T]):
    """Process-local, bounded by age and count. Each instance uses one fixed TTL."""

    def __init__(self, lifetime: int, capacity: int) -> None:
        self.lifetime = lifetime
        self.capacity = capacity
        self.entries: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def issue(self, value: T) -> str:
        now = time.monotonic()
        while self.entries:
            first = next(iter(self.entries))
            if len(self.entries) < self.capacity and self.entries[first][0] > now:
                break
            self.entries.popitem(last=False)
        token = secrets.token_urlsafe(32)
        self.entries[token] = (now + self.lifetime, value)
        return token

    def read(self, token: str, *, consume: bool = False) -> T | None:
        item = self.entries.pop(token, None) if consume else self.entries.get(token)
        if item is None:
            return None
        expires, value = item
        if expires <= time.monotonic():
            self.entries.pop(token, None)
            return None
        return value

    def discard(self, token: str) -> None:
        self.entries.pop(token, None)


class IdentityService:
    def __init__(self, settings: IdentitySettings) -> None:
        self.settings = settings
        self._browser_provider: BrowserIdentityProvider | None = None
        self._request_provider: RequestIdentityProvider | None = None
        self._pending = ExpiringTokens[PendingLogin](LOGIN_LIFETIME, capacity=1024)
        self._sessions = ExpiringTokens[ApplicationIdentity](SESSION_LIFETIME, capacity=10_000)
        prefix = "__Host-" if settings.secure_cookies else ""
        self.session_cookie = f"{prefix}process-flow-session"
        self.pending_cookie = f"{prefix}process-flow-login"
        self.cookie_path = "/" if settings.secure_cookies else "/api"
        try:
            provider = import_module(settings.adapter_module).create_provider()
        except (ImportError, AttributeError, TypeError):
            raise RuntimeError("Could not load the configured identity adapter's create_provider()") from None
        if settings.flow == "request":
            if not callable(getattr(provider, "authenticate_request", None)):
                raise RuntimeError("The request identity adapter must implement authenticate_request")
            self._request_provider = cast(RequestIdentityProvider, provider)
        else:
            if not all(callable(getattr(provider, method, None)) for method in ("begin_login", "complete_login")):
                raise RuntimeError("The session identity adapter must implement begin_login and complete_login")
            self._browser_provider = cast(BrowserIdentityProvider, provider)

    async def authenticate(self, request: Request) -> ApplicationIdentity | None:
        if self._request_provider is not None:
            verified = await self._request_provider.authenticate_request(request)
            return ApplicationIdentity.from_verified(verified) if verified is not None else None
        return self._sessions.read(request.cookies.get(self.session_cookie, ""))

    async def start_login(self, request: Request, return_to: str) -> tuple[str, str]:
        assert self._browser_provider is not None
        pending = PendingLogin(
            state=secrets.token_urlsafe(32), nonce=secrets.token_urlsafe(32),
            code_verifier=secrets.token_urlsafe(48), return_to=return_to,
        )
        target = await self._browser_provider.begin_login(
            request, redirect_uri=self.settings.redirect_uri, state=pending.state,
            nonce=pending.nonce, code_challenge=pending.code_challenge,
        )
        try:
            url = urlsplit(target)
            schemes = ("https",) if self.settings.secure_cookies else ("http", "https")
            if url.scheme not in schemes or url.hostname is None or url.username is not None:
                raise ValueError
        except (TypeError, ValueError):
            raise IdentityProviderError("Invalid identity provider redirect") from None
        self._pending.discard(request.cookies.get(self.pending_cookie, ""))
        return target, self._pending.issue(pending)

    async def finish_login(self, request: Request) -> tuple[ApplicationIdentity, str]:
        assert self._browser_provider is not None
        pending = self._pending.read(request.cookies.get(self.pending_cookie, ""), consume=True)
        if pending is None:
            raise IdentityProviderError("Login expired or was already used")
        verified = await self._browser_provider.complete_login(
            request, redirect_uri=self.settings.redirect_uri, state=pending.state,
            nonce=pending.nonce, code_verifier=pending.code_verifier,
        )
        return ApplicationIdentity.from_verified(verified), pending.return_to

    def set_login_cookie(self, response: Response, token: str) -> None:
        response.set_cookie(
            self.pending_cookie, token, max_age=LOGIN_LIFETIME, path=self.cookie_path,
            secure=self.settings.secure_cookies, httponly=True,
            samesite="none" if self.settings.callback_method == "POST" else "lax",
        )

    def set_session(self, request: Request, response: Response, identity: ApplicationIdentity) -> None:
        self.clear_login_cookie(response)
        self._sessions.discard(request.cookies.get(self.session_cookie, ""))
        response.set_cookie(
            self.session_cookie, self._sessions.issue(identity), max_age=SESSION_LIFETIME,
            path=self.cookie_path, secure=self.settings.secure_cookies, httponly=True, samesite="lax",
        )

    def clear_login_cookie(self, response: Response) -> None:
        response.delete_cookie(
            self.pending_cookie, path=self.cookie_path, secure=self.settings.secure_cookies, httponly=True,
            samesite="none" if self.settings.callback_method == "POST" else "lax",
        )

    def sign_out(self, request: Request, response: Response) -> None:
        self._sessions.discard(request.cookies.get(self.session_cookie, ""))
        self._pending.discard(request.cookies.get(self.pending_cookie, ""))
        self.clear_login_cookie(response)
        response.delete_cookie(
            self.session_cookie, path=self.cookie_path, secure=self.settings.secure_cookies,
            httponly=True, samesite="lax",
        )
