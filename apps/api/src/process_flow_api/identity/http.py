from __future__ import annotations

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Receive, Scope, Send

from .provider import ApplicationIdentity, IdentityProviderError, get_current_user
from .service import CALLBACK_PATH, IdentityService

LOGIN_PATH = "/api/auth/login"
LOGOUT_PATH = "/api/auth/logout"
DOCS_ALIASES = ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect")
PRIVATE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _error(detail: str, status: int) -> JSONResponse:
    return JSONResponse({"detail": detail}, status, headers=PRIVATE_HEADERS)


def _set_identity(request: Request, identity: ApplicationIdentity) -> None:
    request.state.application_identity = identity
    request.state.authenticated_user_id = identity.user_id


def _trusted_origin(request: Request, service: IdentityService) -> bool:
    origins = request.headers.getlist("origin")
    if not origins and service.settings.flow == "request":
        return True
    return len(origins) == 1 and origins[0] in {
        service.settings.api_origin, service.settings.viewer_origin,
    }


class IdentityMiddleware:
    def __init__(self, app: ASGIApp, *, service: IdentityService) -> None:
        self.app = app
        self.service = service
        self.public_routes = {
            ("GET", "/api/health"), ("GET", LOGIN_PATH),
            (service.settings.callback_method, CALLBACK_PATH),
            *(("GET", path) for path in DOCS_ALIASES),
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        if self.service.settings.mode == "oidc-dev" and (
            request.client is None or request.client.host not in {"127.0.0.1", "::1"}
        ):
            await _error("Local development sign-in requires a loopback connection", 403)(scope, receive, send)
            return
        if (request.method, scope["path"]) not in self.public_routes:
            try:
                identity = await self.service.authenticate(request)
            except IdentityProviderError:
                identity = None
            if identity is None:
                await _error("Authentication required", 401)(scope, receive, send)
                return
            if request.method not in SAFE_METHODS and not _trusted_origin(request, self.service):
                await _error("Request origin is not allowed", 403)(scope, receive, send)
                return
            _set_identity(request, identity)
            if self.service.settings.flow == "request":
                request.app.state.store.access.remember(identity)

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in PRIVATE_HEADERS.items():
                    headers[name] = value
            await send(message)

        await self.app(scope, receive, private_send)


def identity_router(service: IdentityService) -> APIRouter:
    router = APIRouter(tags=["identity"])

    async def redirect_api_docs(request: Request):
        root_path = request.scope.get("root_path", "").rstrip("/")
        route_path = request.scope["route"].path
        return RedirectResponse(f"{root_path}/api{route_path}")

    for path in DOCS_ALIASES:
        router.add_api_route(path, redirect_api_docs, methods=["GET"], include_in_schema=False)

    @router.get("/api/auth/me")
    async def me(request: Request):
        identity = get_current_user(request)
        if identity is None:
            return _error("Authentication required", 401)
        payload = {
            "userId": identity.user_id,
            "preferredUsername": identity.preferred_username,
            "isSuperManager": request.app.state.store.access.is_manager(identity.user_id),
            "displayName": identity.display_name,
            "canSignOut": service.settings.flow == "session",
        }
        return JSONResponse(payload, headers=PRIVATE_HEADERS)

    @router.get(LOGIN_PATH)
    async def login(request: Request, returnTo: str = "/"):
        if (
            not returnTo.startswith("/") or returnTo.startswith("//") or len(returnTo) > 4096
            or "\\" in returnTo or any(ord(character) < 32 or ord(character) == 127 for character in returnTo)
        ):
            return _error("Invalid login return path", 400)
        if service.settings.flow == "request":
            try:
                identity = await service.authenticate(request)
            except IdentityProviderError:
                identity = None
            if identity is None:
                return _error("Authentication required", 401)
            _set_identity(request, identity)
            return RedirectResponse(service.settings.viewer_origin + returnTo, status_code=303)
        try:
            target, token = await service.start_login(request, returnTo)
        except IdentityProviderError:
            return _error("Could not start sign-in with the identity provider", 502)
        response = RedirectResponse(target, status_code=303)
        service.set_login_cookie(response, token)
        return response

    @router.api_route(CALLBACK_PATH, methods=[service.settings.callback_method])
    async def callback(request: Request):
        if service.settings.flow != "session":
            return _error("Login callback is unavailable", 404)
        try:
            identity, return_to = await service.finish_login(request)
        except IdentityProviderError:
            failed = _error("Sign-in expired or could not be verified. Start sign-in again.", 400)
            service.clear_login_cookie(failed)
            return failed
        response = RedirectResponse(service.settings.viewer_origin + return_to, status_code=303)
        request.app.state.store.access.remember(identity)
        service.set_session(request, response, identity)
        _set_identity(request, identity)
        return response

    @router.post(LOGOUT_PATH, status_code=204)
    async def logout(request: Request):
        if service.settings.flow != "session":
            return _error("App sign-out is unavailable", 404)
        response = Response(status_code=204, headers=PRIVATE_HEADERS)
        service.sign_out(request, response)
        return response

    return router
