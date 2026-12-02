"""OIDC adapter for the loopback development identity provider."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from fastapi import Request

from .provider import IdentityProviderError, VerifiedIdentity


@dataclass(frozen=True)
class OidcProvider:
    issuer: str
    client_id: str

    async def begin_login(
        self,
        request: Request,
        *,
        redirect_uri: str,
        state: str,
        nonce: str,
        code_challenge: str,
    ) -> str:
        async with self._client() as client:
            metadata = await self._metadata(client)
        parameters = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{self._endpoint(metadata, 'authorization_endpoint')}?{urlencode(parameters)}"

    async def complete_login(
        self,
        request: Request,
        *,
        redirect_uri: str,
        state: str,
        nonce: str,
        code_verifier: str,
    ) -> VerifiedIdentity:
        states = request.query_params.getlist("state")
        if len(states) != 1 or not secrets.compare_digest(states[0].encode("utf-8"), state.encode("utf-8")):
            raise IdentityProviderError("OIDC callback state does not match the login request")
        codes = request.query_params.getlist("code")
        if "error" in request.query_params or len(codes) != 1 or not codes[0]:
            raise IdentityProviderError("OIDC provider did not return an authorization code")

        async with self._client() as client:
            metadata = await self._metadata(client)
            token_response = await self._json(
                client,
                "POST",
                self._endpoint(metadata, "token_endpoint"),
                data={
                    "grant_type": "authorization_code",
                    "client_id": self.client_id,
                    "redirect_uri": redirect_uri,
                    "code": codes[0],
                    "code_verifier": code_verifier,
                },
            )
            id_token = token_response.get("id_token")
            if not isinstance(id_token, str):
                raise IdentityProviderError("OIDC provider did not return an ID token")
            keys = await self._json(client, "GET", self._endpoint(metadata, "jwks_uri"))

        return self._verify_identity(id_token, keys, nonce)

    async def _metadata(self, client: httpx.AsyncClient) -> dict[str, Any]:
        metadata = await self._json(client, "GET", f"{self.issuer}/.well-known/openid-configuration")
        if metadata.get("issuer") != self.issuer:
            raise IdentityProviderError("OIDC discovery issuer does not match configuration")
        return metadata

    def _endpoint(self, metadata: dict[str, Any], name: str) -> str:
        value = metadata.get(name)
        if not isinstance(value, str):
            raise IdentityProviderError("OIDC discovery document is missing an endpoint")
        issuer_url = urlsplit(self.issuer)
        try:
            endpoint_url = urlsplit(value)
        except ValueError:
            raise IdentityProviderError("Invalid OIDC discovery endpoint") from None
        if (
            (endpoint_url.scheme, endpoint_url.netloc) != (issuer_url.scheme, issuer_url.netloc)
            or not endpoint_url.path
            or endpoint_url.query
            or endpoint_url.fragment
        ):
            raise IdentityProviderError("OIDC discovery endpoint must use the configured issuer origin")
        return value

    def _verify_identity(self, id_token: str, jwks: dict[str, Any], nonce: str) -> VerifiedIdentity:
        try:
            header = jwt.get_unverified_header(id_token)
            key_id = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(key_id, str) or not key_id:
                raise IdentityProviderError("Unsupported OIDC ID token signature")
            keys = jwks.get("keys")
            if not isinstance(keys, list):
                raise IdentityProviderError("Invalid OIDC signing key set")
            matching_keys = [
                key
                for key in keys
                if isinstance(key, dict)
                and key.get("kid") == key_id
                and key.get("kty") == "RSA"
                and key.get("use", "sig") == "sig"
                and key.get("alg", "RS256") == "RS256"
            ]
            if len(matching_keys) != 1:
                raise IdentityProviderError("OIDC signing key is unavailable")
            key = jwt.PyJWK.from_dict(matching_keys[0], algorithm="RS256").key
            claims = jwt.decode(
                id_token,
                key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=self.client_id,
                options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
            )
        except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
            raise IdentityProviderError("OIDC ID token verification failed") from None

        token_nonce = claims["nonce"]
        if not isinstance(token_nonce, str) or not secrets.compare_digest(
            token_nonce.encode("utf-8", errors="surrogatepass"), nonce.encode("utf-8")
        ):
            raise IdentityProviderError("OIDC ID token nonce does not match the login request")
        audience = claims["aud"]
        if audience not in (self.client_id, [self.client_id]):
            raise IdentityProviderError("OIDC ID token has an unexpected audience")
        if claims.get("azp", self.client_id) != self.client_id:
            raise IdentityProviderError("OIDC ID token has an unexpected authorized party")
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject:
            raise IdentityProviderError("OIDC ID token is missing a subject")
        name = claims.get("name")
        return VerifiedIdentity(
            issuer=self.issuer,
            subject=subject,
            preferred_username=claims.get("preferred_username"),
            display_name=name if isinstance(name, str) else None,
        )

    @staticmethod
    def _client() -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=5.0, trust_env=False)

    @staticmethod
    async def _json(client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = await client.request(method, url, **kwargs)
            response.raise_for_status()
            result = response.json()
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            raise IdentityProviderError("OIDC provider request failed") from None
        if not isinstance(result, dict):
            raise IdentityProviderError("OIDC provider returned an invalid document")
        return result


def create_provider() -> OidcProvider:
    issuer = os.environ.get("PROCESS_FLOW_OIDC_ISSUER", "http://127.0.0.1:9000").rstrip("/")
    try:
        url = urlsplit(issuer)
        port = url.port
    except ValueError:
        raise ValueError("PROCESS_FLOW_OIDC_ISSUER must be a loopback HTTP URL") from None
    if (
        url.scheme != "http"
        or url.hostname not in {"127.0.0.1", "localhost", "::1"}
        or port == 0
        or url.username is not None
        or url.query
        or url.fragment
    ):
        raise ValueError("PROCESS_FLOW_OIDC_ISSUER must be a loopback HTTP URL")
    client_id = os.environ.get("PROCESS_FLOW_OIDC_CLIENT_ID", "process-flow-local").strip()
    if not client_id:
        raise ValueError("PROCESS_FLOW_OIDC_CLIENT_ID must be non-empty")
    return OidcProvider(issuer=issuer, client_id=client_id)
