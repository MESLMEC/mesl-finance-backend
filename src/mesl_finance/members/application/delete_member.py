from collections.abc import Callable

from mesl_finance.members.application.ports import MemberUnitOfWork
from mesl_finance.shared.errors import RuleViolation


class DeleteMember:
    """Business action: delete a member only when nothing references it.

    The adapter pre-check names the blocking tables (D-083's pattern); the
    foreign keys stay the database's backstop.
    """

    def __init__(self, unit_of_work: Callable[[str], MemberUnitOfWork]) -> None:
        self._unit_of_work = unit_of_work

    async def __call__(self, member_id: int, actor: str) -> int | None:
        async with self._unit_of_work(actor) as uow:
            if await uow.members.get(member_id) is None:
                return None
            references = await uow.members.references_to(member_id)
            blocking = {table: count for table, count in references.items() if count > 0}
            if blocking:
                named = ", ".join(f"{table} ({count})" for table, count in blocking.items())
                raise RuleViolation(f"member {member_id} is still referenced by: {named}")
            await uow.members.delete(member_id)
            await uow.commit()
        return member_id
