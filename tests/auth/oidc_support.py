"""Local OIDC issuer and signed-token helpers for auth/API tests."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

OIDC_AUDIENCE = "401793034708069207"
OIDC_ORG_ID = "401792999777905495"
OIDC_ROLES_CLAIM = f"urn:zitadel:iam:org:project:{OIDC_AUDIENCE}:roles"
OTHER_ROLES_CLAIM = "urn:zitadel:iam:org:project:roles"


@dataclass
class OIDCProvider:
    issuer: str
    private_key: Any
    other_private_key: Any
    jwk: dict[str, Any]
    userinfo_subjects: list[str]
    _server: ThreadingHTTPServer | None = None
    _thread: threading.Thread | None = None

    @classmethod
    def start(cls) -> OIDCProvider:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        other_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
        jwk.update(kid="test-key", use="sig", alg="RS256")
        holder: dict[str, OIDCProvider] = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                provider = holder["provider"]
                if self.path == "/.well-known/openid-configuration":
                    body: dict[str, Any] = {
                        "issuer": provider.issuer,
                        "jwks_uri": f"{provider.issuer}/jwks",
                        "userinfo_endpoint": f"{provider.issuer}/userinfo",
                    }
                    self._json(200, body)
                    return
                if self.path == "/jwks":
                    self._json(200, {"keys": [provider.jwk]})
                    return
                if self.path == "/userinfo":
                    token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                    try:
                        payload = jwt.decode(
                            token,
                            options={"verify_signature": False, "verify_exp": False},
                            algorithms=["RS256"],
                        )
                    except jwt.PyJWTError:
                        self._json(401, {"error": "invalid_token"})
                        return
                    subject = payload.get("sub", "")
                    provider.userinfo_subjects.append(subject)
                    if subject == "userinfo-unavailable":
                        self._json(503, {"error": "unavailable"})
                    elif subject == "profile-incomplete":
                        self._json(200, {"sub": subject})
                    elif subject == "userinfo-mismatched-sub":
                        self._json(200, {"sub": "some-other-user", "name": "Unexpected person"})
                    elif subject == "userinfo-missing-sub":
                        self._json(200, {"name": f"Member {subject}"})
                    else:
                        self._json(200, {"sub": subject, "name": f"Member {subject}"})
                    return
                self._json(404, {"error": "not_found"})

            def _json(self, status: int, body: dict[str, Any]) -> None:
                encoded = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, format: str, *args: object) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        issuer = f"http://127.0.0.1:{server.server_port}"
        provider = cls(issuer, private_key, other_private_key, jwk, [], _server=server)
        holder["provider"] = provider
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        provider._thread = thread
        thread.start()
        return provider

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join()

    def token(
        self,
        subject: str = "treasurer-subject",
        *,
        role: str | None = "treasurer",
        issuer: str | None = None,
        audience: str | list[str] | None = None,
        expires_in: int = 300,
        include_sub: bool = True,
        include_exp: bool = True,
        org_id: str = OIDC_ORG_ID,
        roles_claim: str = OIDC_ROLES_CLAIM,
        role_value: Any | None = None,
        generic_roles: Any | None = None,
        signing_key: Any | None = None,
        kid: str = "test-key",
    ) -> str:
        import time

        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": issuer or self.issuer,
            "aud": audience if audience is not None else ["401794852888521225", OIDC_AUDIENCE],
            "iat": now,
            "nbf": now,
        }
        if include_sub:
            claims["sub"] = subject
        if include_exp:
            claims["exp"] = now + expires_in
        if role_value is not None:
            claims[roles_claim] = role_value
        elif role is not None:
            claims[roles_claim] = {role: {org_id: "mesl.example"}}
        if generic_roles is not None:
            claims[OTHER_ROLES_CLAIM] = generic_roles
        return jwt.encode(
            claims,
            signing_key or self.private_key,
            algorithm="RS256",
            headers={"kid": kid},
        )

    def authorization(self, **token_options: Any) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(**token_options)}"}
