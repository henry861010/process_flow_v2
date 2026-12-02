"""The contract implemented by a deployment's identity adapter."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Protocol

from fastapi import Request


class IdentityProviderError(Exception):
    """An expected failure to obtain or verify an external identity."""


@dataclass(frozen=True)
class VerifiedIdentity:
    issuer: str
    subject: str
    display_name: str | None = None
    preferred_username: str | None = None


class BrowserIdentityProvider(Protocol):
    async def begin_login(
        self, request: Request, *, redirect_uri: str, state: str, nonce: str, code_challenge: str
    ) -> str: ...

    async def complete_login(
        self, request: Request, *, redirect_uri: str, state: str, nonce: str, code_verifier: str
    ) -> VerifiedIdentity: ...


class RequestIdentityProvider(Protocol):
    async def authenticate_request(self, request: Request) -> VerifiedIdentity | None: ...


@dataclass(frozen=True)
class ApplicationIdentity:
    user_id: str
    display_name: str | None
    preferred_username: str | None = None

    @classmethod
    def from_verified(cls, identity: VerifiedIdentity) -> ApplicationIdentity:
        if not isinstance(identity, VerifiedIdentity) or not all(
            isinstance(value, str) and value.strip() for value in (identity.issuer, identity.subject)
        ):
            raise IdentityProviderError("A verified issuer and subject are required")
        # The pair is namespaced and unambiguous, even if either value includes delimiters.
        key = json.dumps([identity.issuer, identity.subject], ensure_ascii=True).encode("ascii")
        name = identity.display_name if isinstance(identity.display_name, str) else None
        username = identity.preferred_username.strip() if isinstance(identity.preferred_username, str) else ""
        return cls(f"usr_{hashlib.sha256(key).hexdigest()}", name, username or None)


def get_current_user(request: Request) -> ApplicationIdentity | None:
    """Read the application identity populated by the authenticated request boundary."""
    return getattr(request.state, "application_identity", None)
