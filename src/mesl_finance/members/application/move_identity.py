from collections.abc import Callable
from dataclasses import dataclass

from mesl_finance.members.application.ports import MemberUnitOfWork
from mesl_finance.members.domain.identity import IdentityView
from mesl_finance.shared.errors import ValidationFailed


@dataclass(frozen=True)
class MoveIdentityCommand:
    issuer: str
    subject: str


class MoveIdentity:
    """Business action: re-point one IdP identity to another member in ONE transaction.

    `member_identities` has no UPDATE grant (D-192 Q5=b), so a move is
    DELETE + INSERT. Moving an identity already on the target changes nothing.
    """

    def __init__(self, unit_of_work: Callable[[str], MemberUnitOfWork]) -> None:
        self._unit_of_work = unit_of_work

    async def __call__(
        self, target_member_id: int, command: MoveIdentityCommand, actor: str
    ) -> IdentityView | None:
        if not command.issuer.strip() or not command.subject.strip():
            raise ValidationFailed("issuer and subject must not be blank")

        async with self._unit_of_work(actor) as uow:
            owner = await uow.identities.member_id_for(command.issuer, command.subject)
            if owner is None:
                return None
            if owner == target_member_id:
                return IdentityView(
                    member_id=target_member_id,
                    issuer=command.issuer,
                    subject=command.subject,
                )
            if await uow.members.get(target_member_id) is None:
                return None
            view = await uow.identities.move(command.issuer, command.subject, target_member_id)
            await uow.commit()
        return view
