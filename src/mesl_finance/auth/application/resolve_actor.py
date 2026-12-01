from mesl_finance.auth.application.ports import (
    IdentityDirectory,
    MemberProvisioner,
    TokenVerifier,
    UserInfoProvider,
)
from mesl_finance.auth.domain.principal import Principal
from mesl_finance.shared.errors import Forbidden, ProfileIncomplete, Unique


class ResolveActor:
    """Verify caller identity, resolve its finance member, then enforce treasurer access."""

    def __init__(
        self,
        verifier: TokenVerifier,
        identities: IdentityDirectory,
        userinfo: UserInfoProvider,
        provisioner: MemberProvisioner,
    ) -> None:
        self._verifier = verifier
        self._identities = identities
        self._userinfo = userinfo
        self._provisioner = provisioner

    async def __call__(self, token: str) -> str:
        principal = await self._verifier.verify(token)
        if not principal.has_finance_role:
            raise Forbidden

        member_id = await self._member_id(principal)
        if member_id is None:
            name = await self._userinfo.name_for(token, principal.subject)
            if name is None or not name.strip():
                raise ProfileIncomplete("Update your account profile with your name")
            try:
                member_id = await self._provisioner.provision(
                    name=name,
                    subject=principal.subject,
                    actor=principal.subject,
                )
            except Unique:
                # Another first login may have committed the same (issuer, subject).
                member_id = await self._member_id(principal)
                if member_id is None:
                    raise

        if not principal.is_treasurer:
            raise Forbidden
        return str(member_id)

    async def _member_id(self, principal: Principal) -> int | None:
        return await self._identities.member_id_for(
            issuer=principal.issuer,
            subject=principal.subject,
            actor=principal.subject,
        )
