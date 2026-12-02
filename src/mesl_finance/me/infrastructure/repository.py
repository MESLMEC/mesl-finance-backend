"""SQL for the member's own reads (issue #16, stage 3).

PostgreSQL owns every number: `member_standing()` (:582-625), `entries_current`
(:426-430) joined to `ledger_lines` for the signed amount, and `who_has_what`
(:845) for non-zero holdings. The adapter only scopes each read to the caller
and adds no rule of its own.
"""

from typing import Any

from mesl_finance.fees.domain.dues import StandingView
from mesl_finance.me.domain.me_reads import MyLoan, MyTransaction
from mesl_finance.shared.infrastructure.database import SqlUnitOfWork


class SqlMeRepository:
    def __init__(self, uow: SqlUnitOfWork) -> None:
        self._uow = uow

    async def standing(self, member_id: int) -> StandingView:
        """The caller's row of `member_standing()` (db/schema.sql:582-625)."""
        result = await self._uow.execute(
            """
            SELECT who_id, who_name, is_member_now, weeks_owed, owed, credits,
                   balance, weeks_overdue, oldest_unpaid_week
              FROM member_standing()
             WHERE who_id = :member_id
            """,
            {"member_id": member_id},
        )
        return _standing_view(result.mappings().one())

    async def transactions(self, member_id: int) -> list[MyTransaction]:
        """`entries_current` rows linked to the caller, their lines summed, id order."""
        result = await self._uow.execute(
            """
            SELECT x.id, x.kind::text AS kind, x.occurred_on, x.note,
                   x.source::text AS source, coalesce(sum(l.amount), 0)::int AS amount
              FROM entries_current x
              JOIN ledger_lines l ON l.transaction_id = x.id
             WHERE x.member_id = :member_id
             GROUP BY x.id, x.kind, x.occurred_on, x.note, x.source
             ORDER BY x.id
            """,
            {"member_id": member_id},
        )
        return [_transaction_view(row) for row in result.mappings().all()]

    async def loans(self, member_id: int) -> list[MyLoan]:
        """The caller's non-zero `who_has_what` rows, in the view's own order."""
        result = await self._uow.execute(
            """
            SELECT asset_id, asset_name, quantity
              FROM who_has_what
             WHERE member_id = :member_id
            """,
            {"member_id": member_id},
        )
        return [
            MyLoan(
                asset_id=int(row["asset_id"]),
                asset_name=str(row["asset_name"]),
                quantity=int(row["quantity"]),
            )
            for row in result.mappings().all()
        ]


def _standing_view(row: Any) -> StandingView:
    return StandingView(
        member_id=int(row["who_id"]),
        member_name=str(row["who_name"]),
        is_member_now=bool(row["is_member_now"]),
        weeks_owed=int(row["weeks_owed"]),
        owed=int(row["owed"]),
        credits=int(row["credits"]),
        balance=int(row["balance"]),
        weeks_overdue=int(row["weeks_overdue"]),
        oldest_unpaid_week=row["oldest_unpaid_week"],
    )


def _transaction_view(row: Any) -> MyTransaction:
    return MyTransaction(
        id=int(row["id"]),
        kind=str(row["kind"]),
        occurred_on=row["occurred_on"],
        note=str(row["note"]),
        source=None if row["source"] is None else str(row["source"]),
        amount=int(row["amount"]),
    )
