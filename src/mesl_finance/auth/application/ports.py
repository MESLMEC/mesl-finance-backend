from typing import Protocol

from mesl_finance.auth.domain.principal import Principal


class TokenVerifier(Protocol):
    async def verify(self, token: str) -> Principal:
        """Verify an access token and return its trusted claims."""
        ...


class UserInfoProvider(Protocol):
    async def name_for(self, access_token: str, subject: str) -> str | None:
        """Return the profile name, or None when IdP profile lacks one."""
        ...


class IdentityDirectory(Protocol):
    async def member_id_for(self, issuer: str, subject: str, actor: str) -> int | None: ...


class MemberProvisioner(Protocol):
    async def provision(self, name: str, subject: str, actor: str) -> int: ...
