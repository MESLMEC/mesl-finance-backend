import asyncio
from dataclasses import dataclass
from typing import Any, cast

import httpx
import jwt
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError
from jwt.jwks_client import PyJWKClient

from mesl_finance.auth.domain.principal import FINANCE_ROLES, Principal
from mesl_finance.shared.errors import InvalidToken, UpstreamUnavailable


@dataclass(frozen=True)
class OidcMetadata:
    jwks_uri: str
    userinfo_endpoint: str


class OidcDiscovery:
    def __init__(self, issuer: str) -> None:
        self._issuer = issuer
        self._metadata: OidcMetadata | None = None

    async def get(self) -> OidcMetadata:
        if self._metadata is not None:
            return self._metadata
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(f"{self._issuer}/.well-known/openid-configuration")
                response.raise_for_status()
                raw_document = response.json()
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise UpstreamUnavailable from exc

        if not isinstance(raw_document, dict):
            raise UpstreamUnavailable("OIDC discovery returned invalid metadata")
        document = cast(dict[str, Any], raw_document)
        if document.get("issuer") != self._issuer:
            raise UpstreamUnavailable("OIDC discovery returned invalid metadata")
        jwks_uri = document.get("jwks_uri")
        userinfo_endpoint = document.get("userinfo_endpoint")
        if not isinstance(jwks_uri, str) or not jwks_uri:
            raise UpstreamUnavailable("OIDC discovery omitted jwks_uri")
        if not isinstance(userinfo_endpoint, str) or not userinfo_endpoint:
            raise UpstreamUnavailable("OIDC discovery omitted userinfo_endpoint")

        self._metadata = OidcMetadata(jwks_uri, userinfo_endpoint)
        return self._metadata


class OidcAccessTokenVerifier:
    def __init__(
        self,
        issuer: str,
        audience: str,
        roles_claim: str,
        org_id: str,
        discovery: OidcDiscovery,
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._roles_claim = roles_claim
        self._org_id = org_id
        self._discovery = discovery
        self._jwks_client: PyJWKClient | None = None

    async def verify(self, token: str) -> Principal:
        metadata = await self._discovery.get()
        if self._jwks_client is None:
            self._jwks_client = PyJWKClient(metadata.jwks_uri)
        try:
            signing_key = await asyncio.to_thread(self._jwks_client.get_signing_key_from_jwt, token)
        except PyJWKClientConnectionError as exc:
            raise UpstreamUnavailable from exc
        except PyJWKClientError as exc:
            raise InvalidToken from exc

        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=self._audience,
                issuer=self._issuer,
                options={"require": ["iss", "sub", "aud", "exp", "nbf"]},
            )
        except jwt.PyJWTError as exc:
            raise InvalidToken from exc

        subject = claims["sub"]
        if not isinstance(subject, str) or not subject.strip():
            raise InvalidToken
        roles = self._roles(claims.get(self._roles_claim))
        return Principal(issuer=self._issuer, subject=subject, roles=roles)

    def _roles(self, claim: Any) -> frozenset[str]:
        if not isinstance(claim, dict):
            return frozenset()
        role_grants = cast(dict[str, Any], claim)
        roles: set[str] = set()
        for role, grants in role_grants.items():
            if role not in FINANCE_ROLES or not isinstance(grants, dict):
                continue
            organization_grants = cast(dict[str, Any], grants)
            domain = organization_grants.get(self._org_id)
            if isinstance(domain, str) and domain.strip():
                roles.add(role)
        return frozenset(roles)
