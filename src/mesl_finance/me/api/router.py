from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request

from mesl_finance.auth.api.dependencies import current_member
from mesl_finance.auth.domain.principal import Caller
from mesl_finance.fees.api.schemas import StandingOut
from mesl_finance.fees.domain.dues import StandingView
from mesl_finance.me.api.schemas import MyLoanOut, MyTransactionOut
from mesl_finance.me.application.read_me import GetMyStanding, ListMyLoans, ListMyTransactions
from mesl_finance.me.domain.me_reads import MyLoan, MyTransaction
from mesl_finance.shared.api.responses import problem_responses

router = APIRouter(tags=["me"])


def get_my_standing_use_case(request: Request) -> GetMyStanding:
    return cast(GetMyStanding, request.app.state.get_my_standing)


def get_my_transactions_use_case(request: Request) -> ListMyTransactions:
    return cast(ListMyTransactions, request.app.state.list_my_transactions)


def get_my_loans_use_case(request: Request) -> ListMyLoans:
    return cast(ListMyLoans, request.app.state.list_my_loans)


def _standing_out(view: StandingView) -> StandingOut:
    return StandingOut(
        member_id=view.member_id,
        member_name=view.member_name,
        is_member_now=view.is_member_now,
        weeks_owed=view.weeks_owed,
        owed=view.owed,
        credits=view.credits,
        balance=view.balance,
        weeks_overdue=view.weeks_overdue,
        oldest_unpaid_week=view.oldest_unpaid_week,
    )


def _transaction_out(view: MyTransaction) -> MyTransactionOut:
    return MyTransactionOut(
        id=view.id,
        kind=view.kind,
        occurred_on=view.occurred_on,
        note=view.note,
        source=view.source,
        amount=view.amount,
    )


def _loan_out(view: MyLoan) -> MyLoanOut:
    return MyLoanOut(
        asset_id=view.asset_id,
        asset_name=view.asset_name,
        quantity=view.quantity,
    )


@router.get(
    "/me/standing",
    summary="My own dues, credits and balance",
    responses=problem_responses(401),
)
async def get_my_standing(
    caller: Annotated[Caller, Depends(current_member)],
    get_standing: Annotated[GetMyStanding, Depends(get_my_standing_use_case)],
) -> StandingOut:
    """Only the caller's own row of `member_standing()` (B-01).

    Every number is PostgreSQL's, computed for the database's current date:
    `owed` is the weekly rates their membership periods cover, `credits` is
    their fee payments minus refunds plus adjustments, and `balance` is
    `credits - owed` (negative = behind). A member with no membership period
    answers zeros and `is_member_now: false`.
    """
    return _standing_out(await get_standing(caller.member_id))


@router.get(
    "/me/transactions",
    summary="My own fee payments and refunds",
    responses=problem_responses(401),
)
async def get_my_transactions(
    caller: Annotated[Caller, Depends(current_member)],
    list_transactions: Annotated[ListMyTransactions, Depends(get_my_transactions_use_case)],
) -> list[MyTransactionOut]:
    """The ledger entries linked to the caller, every tenure, in id order.

    Each row is `{id, kind, occurred_on, note, source, amount}`: `amount` is
    the entry's signed net effect, so a weekly fee paid is positive and a
    refund is negative. A wrong amount is never edited; a fix shows only its
    replacement (db/schema.sql:426-430). No rows is `[]`, never 404.
    """
    return [_transaction_out(view) for view in await list_transactions(caller.member_id)]


@router.get(
    "/me/loans",
    summary="The assets I still hold",
    responses=problem_responses(401),
)
async def get_my_loans(
    caller: Annotated[Caller, Depends(current_member)],
    list_loans: Annotated[ListMyLoans, Depends(get_my_loans_use_case)],
) -> list[MyLoanOut]:
    """The caller's non-zero holdings from `who_has_what` (B-01).

    A fully returned lend leaves the list; `quantity` is what is still held.
    No holdings is `[]`, never 404.
    """
    return [_loan_out(view) for view in await list_loans(caller.member_id)]
