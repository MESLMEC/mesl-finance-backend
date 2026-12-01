from typing import Any, cast

import httpx

from mesl_finance.auth.infrastructure.oidc import OidcDiscovery
from mesl_finance.shared.errors import UpstreamUnavailable


class OidcUserInfo:
    def __init__(self, discovery: OidcDiscovery) -> None:
        self._discovery = discovery

    async def name_for(self, access_token: str, subject: str) -> str | None:
        metadata = await self._discovery.get()
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    metadata.userinfo_endpoint,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                response.raise_for_status()
                raw_document = response.json()
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise UpstreamUnavailable from exc

        if not isinstance(raw_document, dict):
            raise UpstreamUnavailable("Userinfo returned an invalid profile")
        document = cast(dict[str, Any], raw_document)
        if document.get("sub") != subject:
            raise UpstreamUnavailable("Userinfo returned a profile for a different subject")
        name = document.get("name")
        return name if isinstance(name, str) else None
