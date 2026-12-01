from collections.abc import Callable
from typing import Any

from mesl_finance.members.application.ports import MemberUnitOfWork
from mesl_finance.members.domain.identity import IdentityView
from mesl_finance.shared.infrastructure.database import SqlUnitOfWork


def _identity_view(row: Any) -> IdentityView:
    return IdentityView(member_id=int(row[0]), issuer=str(row[1]), subject=str(row[2]))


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

    async def move(self, issuer: str, subject: str, member_id: int) -> IdentityView | None:
        # No UPDATE grant: the move is DELETE + INSERT in the caller's transaction.
        deleted = await self._uow.execute(
            """
            DELETE FROM member_identities
            WHERE issuer = :issuer AND subject = :subject
            RETURNING member_id
            """,
            {"issuer": issuer, "subject": subject},
        )
        if deleted.first() is None:
            return None
        await self._uow.execute(
            """
            INSERT INTO member_identities (member_id, issuer, subject)
            VALUES (:member_id, :issuer, :subject)
            """,
            {"member_id": member_id, "issuer": issuer, "subject": subject},
        )
        return IdentityView(member_id=member_id, issuer=issuer, subject=subject)

    async def list_for(self, member_id: int) -> list[IdentityView] | None:
        exists = await self._uow.execute("SELECT 1 FROM members WHERE id = :id", {"id": member_id})
        if exists.first() is None:
            return None
        result = await self._uow.execute(
            """
            SELECT member_id, issuer, subject FROM member_identities
            WHERE member_id = :member_id
            ORDER BY issuer, subject
            """,
            {"member_id": member_id},
        )
        return [_identity_view(row) for row in result.all()]


class SqlMemberIdentityDirectory:
    def __init__(self, unit_of_work: Callable[[str], MemberUnitOfWork]) -> None:
        self._unit_of_work = unit_of_work

    async def member_id_for(self, issuer: str, subject: str, actor: str) -> int | None:
        async with self._unit_of_work(actor) as uow:
            return await uow.identities.member_id_for(issuer, subject)
