"""The three /me read use cases (issue #16, stage 3): read-only self-service.

Approved step brief (the user answered "go", so every labelled suggestion
stands):
- `GET /api/v1/me/standing`, `GET /api/v1/me/transactions` and
  `GET /api/v1/me/loans` are the member's own view (B-01: own dues, own fee
  payments/refunds, the assets still held); a `member` token reaches them while
  every existing route stays treasurer-only.
- Each read opens ONE transaction as the caller, asks the slice's own repository
  (`MeUnitOfWork.me`) for rows scoped by the caller's finance member id, and
  NEVER commits (the 7.5 Q9=a read pattern; the D-085/D-150 port pair).
- The caller's finance member id IS the database actor (`current_actor` returns
  it as text), so each use case takes that actor string and queries with
  `int(actor)`; no route or body value can choose someone else's member id.

What these tests pin (the use cases /code must provide):

    GetMyStanding(unit_of_work)(actor)       -> the repository's answer
    ListMyTransactions(unit_of_work)(actor)  -> the repository's answer
    ListMyLoans(unit_of_work)(actor)         -> the repository's answer

in `mesl_finance.me.application.read_me`, with `MeUnitOfWork.me` exposing
`standing(member_id)`, `transactions(member_id)` and `loans(member_id)`.

The module is imported lazily (D-069): nothing under test exists yet.
"""

from importlib import import_module
from types import ModuleType, TracebackType
from typing import Any, Self

import pytest


def _module(name: str) -> ModuleType:
    try:
        return import_module(name)
    except ModuleNotFoundError:
        pytest.fail(f"{name} does not exist yet")


def _use_case(name: str) -> Any:
    return vars(_module("mesl_finance.me.application.read_me"))[name]


class FakeMe:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    async def standing(self, member_id: int) -> list[str]:
        self.calls.append(("standing", member_id))
        return ["ROW"]

    async def transactions(self, member_id: int) -> list[str]:
        self.calls.append(("transactions", member_id))
        return ["ROW"]

    async def loans(self, member_id: int) -> list[str]:
        self.calls.append(("loans", member_id))
        return ["ROW"]


class FakeUow:
    def __init__(self, actor: str) -> None:
        self.actor = actor
        self.me = FakeMe()
        self.committed = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True


def _factory(uows: list[FakeUow]) -> Any:
    def factory(actor: str) -> FakeUow:
        uows.append(FakeUow(actor))
        return uows[-1]

    return factory


async def test_my_standing_reads_in_one_transaction_as_the_caller() -> None:
    uows: list[FakeUow] = []
    get_my_standing = _use_case("GetMyStanding")(_factory(uows))

    answer = await get_my_standing("7")

    assert answer == ["ROW"]
    assert len(uows) == 1
    assert uows[0].actor == "7"
    assert uows[0].me.calls == [("standing", 7)]
    assert uows[0].committed is False


async def test_my_transactions_asks_for_the_callers_member_id() -> None:
    uows: list[FakeUow] = []
    list_my_transactions = _use_case("ListMyTransactions")(_factory(uows))

    answer = await list_my_transactions("7")

    assert answer == ["ROW"]
    assert len(uows) == 1
    assert uows[0].actor == "7"
    assert uows[0].me.calls == [("transactions", 7)]
    assert uows[0].committed is False


async def test_my_loans_asks_for_the_callers_member_id() -> None:
    uows: list[FakeUow] = []
    list_my_loans = _use_case("ListMyLoans")(_factory(uows))

    answer = await list_my_loans("7")

    assert answer == ["ROW"]
    assert len(uows) == 1
    assert uows[0].actor == "7"
    assert uows[0].me.calls == [("loans", 7)]
    assert uows[0].committed is False
