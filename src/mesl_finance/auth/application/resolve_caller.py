from mesl_finance.auth.application.ports import (
    IdentityDirectory,
    MemberProvisioner,
    TokenVerifier,
    UserInfoProvider,
)
from mesl_finance.auth.domain.principal import Caller, Principal
from mesl_finance.shared.errors import Forbidden, ProfileIncomplete, Unique


class ResolveCaller:
    """Verify caller identity, resolve its finance member, report its role.

    Both finance roles pass (issue #16, stage 3: a member token may call the
    `/me` reads); the treasurer-only gate stays in the `current_actor`
    dependency, so every existing route keeps its 403 for a member.
    """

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

    async def __call__(self, token: str) -> Caller:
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

        return Caller(member_id=str(member_id), is_treasurer=principal.is_treasurer)

    async def _member_id(self, principal: Principal) -> int | None:
        return await self._identities.member_id_for(
            issuer=principal.issuer,
            subject=principal.subject,
            actor=principal.subject,
        )
