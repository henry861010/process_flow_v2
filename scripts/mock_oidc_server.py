#!/usr/bin/env python3
"""Run a synthetic OIDC provider on loopback for Process Flow development."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from base64 import urlsafe_b64encode
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from html import escape
from pathlib import Path
from threading import Lock
from typing import Literal
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response


TEST_ACCOUNTS = {
    "alice": ("synthetic-alice", "Alice (test account)"),
    "bob": ("synthetic-bob", "Bob (test account)"),
    "casey": ("synthetic-casey", "Casey (test account)"),
    **{str(number): (f"synthetic-{number}", f"User {number} (test account)") for number in range(1, 11)},
}
TEST_PASSWORD = "process-flow-test"
DEFAULT_ACCOUNTS_DB = Path(__file__).resolve().parents[1] / ".data" / "mock-oidc-accounts.sqlite3"
AUTHORIZATION_TTL = 300
CODE_TTL = 60
MAX_PENDING = 256
MAX_FORM_BYTES = 4096
USERNAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9._-]{2,31}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
PAGE_HEADERS = {
    **NO_STORE,
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; base-uri 'none'; frame-ancestors 'none'",
}
AUTH_FORM_CSS = """
:root {
    font-family: system-ui, sans-serif;
    color: #172235;
    background: #f1f5f9;
}
* { box-sizing: border-box; }
body {
    margin: 0;
    min-height: 100vh;
    min-height: 100svh;
    display: grid;
    place-items: center;
    padding: 1rem;
}
main {
    width: min(100%, 27rem);
    padding: clamp(1rem, 5vw, 2rem);
    background: #fff;
    border: 1px solid #cbd5e1;
    border-radius: 0.75rem;
}
h1 { margin: 0; font-size: 1.5rem; line-height: 1.25; }
p { margin: 0.5rem 0 0; line-height: 1.5; }
header > p, small { color: #475569; }
form { display: grid; gap: 1rem; margin-top: 1.5rem; }
label { display: block; font-weight: 600; margin-bottom: 0.375rem; }
small { display: block; line-height: 1.5; margin-top: 0.375rem; }
input, button {
    width: 100%;
    min-height: 2.75rem;
    padding: 0.625rem 0.75rem;
    border: 1px solid #64748b;
    border-radius: 0.375rem;
    font: inherit;
}
input { background: #fff; color: inherit; }
button { background: #1d4ed8; color: #fff; border-color: transparent; font-weight: 650; cursor: pointer; }
button:hover { background: #1e40af; }
a { color: #1e40af; text-underline-offset: 0.2em; }
a:hover { color: #1e3a8a; }
footer { margin-top: 0.75rem; }
footer a { display: inline-flex; align-items: center; min-height: 2.75rem; }
:focus-visible { outline: 3px solid #2563eb; outline-offset: 3px; }
[role="alert"] {
    margin-top: 1rem;
    padding: 0.625rem 0.75rem;
    color: #9f1239;
    background: #fff1f2;
    border: 1px solid #fda4af;
    border-radius: 0.375rem;
}
"""
FormIntent = Literal["sign-in", "register"]


@dataclass(frozen=True)
class Account:
    username: str
    subject: str
    display_name: str


class AccountInputError(ValueError):
    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


def password_digest(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3, maxmem=128 * 1024**2)


class AccountStore:
    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                path.touch(mode=0o600, exist_ok=False)
            except FileExistsError:
                pass
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.lock = Lock()
        self.dummy_salt = secrets.token_bytes(16)
        with self.connection:
            self.connection.execute(
                """CREATE TABLE IF NOT EXISTS mock_accounts (
                    username TEXT PRIMARY KEY,
                    subject TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    salt BLOB NOT NULL,
                    password_digest BLOB NOT NULL
                )"""
            )
        for username, (subject, name) in TEST_ACCOUNTS.items():
            if self._find(username) is None:
                password = username if username.isdecimal() else TEST_PASSWORD
                self._insert(Account(username=username, subject=subject, display_name=name), password)

    def close(self) -> None:
        with self.lock:
            self.connection.close()

    def _find(self, username: str) -> tuple[str, str, bytes, bytes] | None:
        with self.lock:
            return self.connection.execute(
                "SELECT subject, display_name, salt, password_digest FROM mock_accounts WHERE username = ?",
                (username,),
            ).fetchone()

    def _insert(self, account: Account, password: str) -> bool:
        salt = secrets.token_bytes(16)
        digest = password_digest(password, salt)
        with self.lock, self.connection:
            result = self.connection.execute(
                """INSERT INTO mock_accounts (username, subject, display_name, salt, password_digest)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT(username) DO NOTHING""",
                (account.username, account.subject, account.display_name, salt, digest),
            )
            return result.rowcount == 1

    def sign_in(self, username: str, password: str) -> Account:
        error = AccountInputError("The username or password is incorrect.", 401)
        if (username not in TEST_ACCOUNTS and USERNAME_PATTERN.fullmatch(username) is None) or not 1 <= len(password) <= MAX_PASSWORD_LENGTH:
            raise error
        row = self._find(username)
        if row is None:
            password_digest(password, self.dummy_salt)
            raise error
        subject, display_name, salt, stored_digest = row
        if not hmac.compare_digest(password_digest(password, salt), stored_digest):
            raise error
        return Account(username=username, subject=subject, display_name=display_name)

    def register(self, username: str, password: str, display_name: str) -> Account:
        if USERNAME_PATTERN.fullmatch(username) is None:
            raise AccountInputError(
                "Use 3–32 letters, numbers, dots, underscores or hyphens. Start with a letter or number."
            )
        if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
            raise AccountInputError(f"Use a password with {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters.")
        if len(display_name) > 80 or any(not char.isprintable() for char in display_name):
            raise AccountInputError("Enter a display name with up to 80 printable characters.")
        account = Account(
            username=username, subject=f"synthetic-{secrets.token_urlsafe(24)}", display_name=display_name or username,
        )
        if not self._insert(account, password):
            raise AccountInputError("That username is already registered.", 409)
        return account


@dataclass(frozen=True)
class Authorization:
    state: str
    nonce: str
    code_challenge: str
    expires_at: float
    account: Account | None = None


def register(records: dict[str, Authorization], authorization: Authorization) -> str:
    now = time.monotonic()
    for key, entry in list(records.items()):
        if entry.expires_at <= now:
            del records[key]
    if len(records) >= MAX_PENDING:
        raise HTTPException(429, "Too many outstanding login requests")
    key = secrets.token_urlsafe(32)
    records[key] = authorization
    return key


def consume(records: dict[str, Authorization], key: str) -> Authorization | None:
    authorization = records.pop(key, None)
    if authorization is None or authorization.expires_at <= time.monotonic():
        return None
    return authorization


async def form_fields(request: Request) -> dict[str, str]:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/x-www-form-urlencoded":
        raise HTTPException(415, "Expected URL-encoded form data")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_FORM_BYTES:
            raise HTTPException(413, "Form is too large")
        raw.extend(chunk)
    try:
        fields = parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=12, errors="strict")
    except ValueError:
        raise HTTPException(400, "Invalid form data") from None
    if any(len(values) != 1 for values in fields.values()):
        raise HTTPException(400, "Repeated form field")
    return {name: values[0] for name, values in fields.items()}


def account_form(
    ticket: str,
    *,
    intent: FormIntent = "sign-in",
    username: str = "",
    display_name: str = "",
    error: AccountInputError | None = None,
) -> HTMLResponse:
    registering = intent == "register"
    title = "Create a test account" if registering else "Sign in to Process Flow"
    button = "Create account" if registering else "Sign in"
    switch_text = "Back to sign in" if registering else "Create a test account"
    switch_query = urlencode({"ticket": ticket, "intent": "sign-in" if registering else "register"})
    switch_url = escape(f"/authorize/form?{switch_query}")
    error_message = f'<p role="alert">{escape(str(error))}</p>' if error is not None else ""
    username_options = 'aria-describedby="username-help"' if registering else ""
    username_help = (
        '<small id="username-help">Use 3–32 letters, numbers, dots, underscores or hyphens.</small>'
        if registering else ""
    )
    display_name_field = (
        '<div><label for="display-name">Display name (optional)</label>'
        '<input id="display-name" name="display_name" autocomplete="nickname" maxlength="80" '
        f'value="{escape(display_name)}"></div>'
        if registering else ""
    )
    password_options = (
        f'autocomplete="new-password" minlength="{MIN_PASSWORD_LENGTH}" aria-describedby="password-help"'
        if registering else 'autocomplete="current-password"'
    )
    password_help = (
        f'<small id="password-help">Use {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters.</small>'
        if registering else ""
    )
    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{title}</title>
    <link rel="stylesheet" href="/login.css">
</head>
<body>
<main>
    <header>
        <h1>{title}</h1>
        <p>Use a synthetic account for local testing.</p>
    </header>
    {error_message}
    <form method="post" action="/authorize">
        <input type="hidden" name="ticket" value="{escape(ticket)}">
        <input type="hidden" name="intent" value="{intent}">
        <div>
            <label for="username">Username</label>
            <input id="username" name="username" autocomplete="username" autocapitalize="none"
                   spellcheck="false" maxlength="32" required {username_options} value="{escape(username)}">
            {username_help}
        </div>
        {display_name_field}
        <div>
            <label for="password">Password</label>
            <input id="password" name="password" type="password" {password_options}
                   maxlength="{MAX_PASSWORD_LENGTH}" required>
            {password_help}
        </div>
        <button type="submit">{button}</button>
    </form>
    <footer><a href="{switch_url}">{switch_text}</a></footer>
</main>
</body>
</html>""",
        status_code=error.status if error is not None else 200,
        headers=PAGE_HEADERS,
    )


def create_app(*, issuer: str, client_id: str, redirect_uri: str, accounts_db: str | Path = ":memory:") -> FastAPI:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key_id = secrets.token_urlsafe(16)
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk.update({"kid": key_id, "use": "sig", "alg": "RS256"})
    accounts = AccountStore(accounts_db)
    attempts: dict[str, Authorization] = {}
    codes: dict[str, Authorization] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            accounts.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(issuer).hostname or "127.0.0.1"])

    @app.get("/.well-known/openid-configuration")
    async def discovery():
        return {
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/authorize",
            "token_endpoint": f"{issuer}/token",
            "jwks_uri": f"{issuer}/jwks",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"],
            "scopes_supported": ["openid", "profile"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "code_challenge_methods_supported": ["S256"],
        }

    @app.get("/jwks")
    async def jwks():
        return {"keys": [public_jwk]}

    @app.get("/login.css", response_class=Response)
    async def login_css():
        return Response(AUTH_FORM_CSS, media_type="text/css")

    @app.get("/authorize", response_class=HTMLResponse)
    async def authorize(request: Request):
        query = request.query_params
        if len(query.multi_items()) != len(query):
            raise HTTPException(400, "Repeated authorization parameter")
        if query.get("client_id") != client_id or query.get("redirect_uri") != redirect_uri:
            raise HTTPException(400, "Unregistered client or redirect URI")
        state = query.get("state", "")
        nonce = query.get("nonce", "")
        challenge = query.get("code_challenge", "")
        if (
            query.get("response_type") != "code"
            or "openid" not in query.get("scope", "").split()
            or query.get("code_challenge_method") != "S256"
            or re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge) is None
            or not (1 <= len(nonce) <= 256 and 1 <= len(state) <= 256)
        ):
            raise HTTPException(400, "Invalid authorization request")
        ticket = register(attempts, Authorization(state, nonce, challenge, time.monotonic() + AUTHORIZATION_TTL))
        return account_form(ticket)

    @app.get("/authorize/form", response_class=HTMLResponse)
    async def switch_form(ticket: str, intent: FormIntent):
        attempt = attempts.get(ticket)
        if attempt is None or attempt.expires_at <= time.monotonic():
            raise HTTPException(400, "Login request expired or already used")
        return account_form(ticket, intent=intent)

    @app.post("/authorize")
    async def authenticate_account(request: Request):
        if request.headers.get("origin", issuer) != issuer:
            raise HTTPException(403, "Submit credentials from the local sign-in page")
        fields = await form_fields(request)
        intent = fields.get("intent", "sign-in")
        if intent not in ("sign-in", "register"):
            raise HTTPException(400, "Unknown login action")
        ticket = fields.get("ticket", "")
        attempt = consume(attempts, ticket)
        if attempt is None:
            raise HTTPException(400, "Login request expired or already used")

        username = fields.get("username", "").strip()
        if username.isascii():
            username = username.lower()
        password = fields.get("password", "")
        display_name = fields.get("display_name", "").strip()
        try:
            if intent == "register":
                account = await run_in_threadpool(accounts.register, username, password, display_name)
            else:
                account = await run_in_threadpool(accounts.sign_in, username, password)
        except AccountInputError as error:
            attempts[ticket] = attempt
            return account_form(ticket, intent=intent, username=username, display_name=display_name, error=error)
        grant = replace(attempt, account=account, expires_at=time.monotonic() + CODE_TTL)
        code = register(codes, grant)
        parameters = urlencode({"code": code, "state": grant.state})
        return RedirectResponse(f"{redirect_uri}?{parameters}", status_code=303, headers=NO_STORE)

    @app.post("/token")
    async def token(request: Request):
        fields = await form_fields(request)
        if (
            fields.get("grant_type") != "authorization_code"
            or fields.get("client_id") != client_id
            or fields.get("redirect_uri") != redirect_uri
        ):
            return JSONResponse({"error": "invalid_request"}, status_code=400, headers=NO_STORE)
        grant = consume(codes, fields.get("code", ""))
        verifier = fields.get("code_verifier", "")
        if grant is None or grant.account is None or re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier) is None:
            return JSONResponse({"error": "invalid_grant"}, status_code=400, headers=NO_STORE)
        challenge = urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=")
        if not hmac.compare_digest(challenge.decode("ascii"), grant.code_challenge):
            return JSONResponse({"error": "invalid_grant"}, status_code=400, headers=NO_STORE)

        now = int(time.time())
        id_token = jwt.encode(
            {
                "iss": issuer,
                "sub": grant.account.subject,
                "aud": client_id,
                "iat": now,
                "exp": now + 300,
                "nonce": grant.nonce,
                "preferred_username": grant.account.username,
                "name": grant.account.display_name,
            },
            private_key,
            algorithm="RS256",
            headers={"kid": key_id},
        )
        return JSONResponse(
            {
                "access_token": secrets.token_urlsafe(32),
                "token_type": "Bearer",
                "expires_in": 300,
                "id_token": id_token,
            },
            headers=NO_STORE,
        )

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--client-id", default="process-flow-local")
    parser.add_argument("--redirect-uri", default="http://localhost:8000/api/auth/callback")
    parser.add_argument("--accounts-db", type=Path, default=DEFAULT_ACCOUNTS_DB, help="Path to the local test-account database")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not args.client_id.strip():
        parser.error("--client-id must be non-empty")
    try:
        redirect = urlsplit(args.redirect_uri)
        port = redirect.port
    except ValueError:
        parser.error("--redirect-uri must be a loopback HTTP callback URL")
    if (
        redirect.scheme != "http"
        or redirect.hostname not in {"127.0.0.1", "localhost", "::1"}
        or port == 0
        or redirect.username is not None
        or not redirect.path
        or redirect.query
        or redirect.fragment
    ):
        parser.error("--redirect-uri must be a loopback HTTP callback URL")
    app = create_app(
        issuer=f"http://127.0.0.1:{args.port}", client_id=args.client_id, redirect_uri=args.redirect_uri,
        accounts_db=args.accounts_db,
    )
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
