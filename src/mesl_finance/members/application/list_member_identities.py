from collections.abc import Callable

from mesl_finance.members.application.ports import MemberUnitOfWork
from mesl_finance.members.domain.identity import IdentityView


class ListMemberIdentities:
    """Read one member's IdP identities; None when the member does not exist."""

    def __init__(self, unit_of_work: Callable[[str], MemberUnitOfWork]) -> None:
        self._unit_of_work = unit_of_work

    async def __call__(self, member_id: int, actor: str) -> list[IdentityView] | None:
        async with self._unit_of_work(actor) as uow:
            return await uow.identities.list_for(member_id)
