"""The member's three reads (issue #16, stage 3): one transaction each, never
committed.

The caller's finance member id is the transaction's actor (the resolver returns
it as text), so `int(actor)` is the only member id any of these reads can use:
no route path, query or body chooses it. A read opens ONE transaction and never
commits (the 7.5 Q9=a pattern), and the slice declares its own port (D-085).
"""

from collections.abc import Callable

from mesl_finance.fees.domain.dues import StandingView
from mesl_finance.me.application.ports import MeUnitOfWork
from mesl_finance.me.domain.me_reads import MyLoan, MyTransaction


class GetMyStanding:
    """The caller's own standing (dues, credits, balance)."""

    def __init__(self, unit_of_work: Callable[[str], MeUnitOfWork]) -> None:
        self._unit_of_work = unit_of_work

    async def __call__(self, actor: str) -> StandingView:
        async with self._unit_of_work(actor) as uow:
            return await uow.me.standing(int(actor))


class ListMyTransactions:
    """The caller's own fee payments and refunds, in id order."""

    def __init__(self, unit_of_work: Callable[[str], MeUnitOfWork]) -> None:
        self._unit_of_work = unit_of_work

    async def __call__(self, actor: str) -> list[MyTransaction]:
        async with self._unit_of_work(actor) as uow:
            return await uow.me.transactions(int(actor))


class ListMyLoans:
    """The assets the caller still holds."""

    def __init__(self, unit_of_work: Callable[[str], MeUnitOfWork]) -> None:
        self._unit_of_work = unit_of_work

    async def __call__(self, actor: str) -> list[MyLoan]:
        async with self._unit_of_work(actor) as uow:
            return await uow.me.loans(int(actor))
