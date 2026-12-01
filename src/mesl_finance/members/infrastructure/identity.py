from collections.abc import Callable

from mesl_finance.members.application.ports import MemberUnitOfWork
from mesl_finance.shared.infrastructure.database import SqlUnitOfWork


class SqlMemberIdentityRepository:
    def __init__(self, uow: SqlUnitOfWork) -> None:
        self._uow = uow

    async def member_id_for(self, issuer: str, subject: str) -> int | None:
        result = await self._uow.execute(
            """
            SELECT member_id FROM member_identities
            WHERE issuer = :issuer AND subject = :subject
            """,
            {"issuer": issuer, "subject": subject},
        )
        row = result.first()
        return None if row is None else int(row[0])

    async def add(self, member_id: int, issuer: str, subject: str) -> None:
        await self._uow.execute(
            """
            INSERT INTO member_identities (member_id, issuer, subject)
            VALUES (:member_id, :issuer, :subject)
            """,
            {"member_id": member_id, "issuer": issuer, "subject": subject},
        )


class SqlMemberIdentityDirectory:
    def __init__(self, unit_of_work: Callable[[str], MemberUnitOfWork]) -> None:
        self._unit_of_work = unit_of_work

    async def member_id_for(self, issuer: str, subject: str, actor: str) -> int | None:
        async with self._unit_of_work(actor) as uow:
            return await uow.identities.member_id_for(issuer, subject)
