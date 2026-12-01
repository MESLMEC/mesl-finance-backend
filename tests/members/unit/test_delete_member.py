"""Unit tests for the DeleteMember use case (issue #16, stage 2).

Approved brief (user: "6. allow delete cors. rest as suggested."):
- `DELETE /api/v1/members/{member_id}` deletes a member ONLY when nothing
  references it; an identity, a membership period, an adjustment, a ledger
  row, an asset event or a handover snapshot blocks the delete;
- the block is named: a `RuleViolation` whose detail lists the referencing
  tables, and nothing is deleted;
- an unknown member is reported missing and commits nothing.

These tests pin the use-case API /code must provide:
    DeleteMember(unit_of_work)(member_id, actor) -> int | None
        # the deleted id, or None when the member does not exist
    MemberRepository.references_to(member_id) -> dict[str, int]
        # table name -> row count (only non-zero counts block)
    MemberRepository.delete(member_id) -> bool

The pre-check names the block instead of letting the foreign key answer
`unknown_reference` (422), following D-083's adapter-pre-check pattern; the
foreign key stays the backstop. Imports are lazy, like the other use-case
tests (D-069).
"""

from importlib import import_module
from types import ModuleType, TracebackType
from typing import Any, Self

import pytest

from mesl_finance.shared.errors import RuleViolation

MEMBER = 5


def _module(name: str) -> ModuleType:
    try:
        return import_module(name)
    except ModuleNotFoundError:
        pytest.fail(f"{name} does not exist yet")


def _delete_class() -> Any:
    return vars(_module("mesl_finance.members.application.delete_member"))["DeleteMember"]


class FakeMembers:
    def __init__(self, existing: set[int], references: dict[str, int] | None = None) -> None:
        self.existing = set(existing)
        self.references = dict(references or {})
        self.deleted: list[int] = []

    async def get(self, member_id: int) -> Any | None:
        return {"id": member_id} if member_id in self.existing else None

    async def references_to(self, member_id: int) -> dict[str, int]:
        assert member_id in self.existing
        return dict(self.references)

    async def delete(self, member_id: int) -> bool:
        self.deleted.append(member_id)
        self.existing.discard(member_id)
        return True


class FakeUow:
    def __init__(self, actor: str, members: FakeMembers) -> None:
        self.actor = actor
        self.members = members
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


def _factory(uows: list[FakeUow], members: FakeMembers) -> Any:
    def factory(actor: str) -> FakeUow:
        uows.append(FakeUow(actor, members))
        return uows[-1]

    return factory


async def test_an_unreferenced_member_is_deleted_and_committed() -> None:
    uows: list[FakeUow] = []
    members = FakeMembers({MEMBER})

    result = await _delete_class()(_factory(uows, members))(MEMBER, actor="treasurer")

    assert len(uows) == 1
    uow = uows[0]
    assert uow.actor == "treasurer"
    assert uow.committed
    assert members.deleted == [MEMBER]
    assert result == MEMBER


async def test_references_block_the_delete_and_are_named() -> None:
    uows: list[FakeUow] = []
    members = FakeMembers(
        {MEMBER},
        {
            "membership_periods": 2,
            "ledger_transactions": 0,
            "tenure_holding_snapshots": 1,
        },
    )

    with pytest.raises(RuleViolation) as caught:
        await _delete_class()(_factory(uows, members))(MEMBER, actor="treasurer")

    assert "membership_periods" in caught.value.detail
    assert "tenure_holding_snapshots" in caught.value.detail
    assert members.deleted == []
    assert not uows[0].committed


async def test_an_unknown_member_is_reported_missing() -> None:
    uows: list[FakeUow] = []
    members = FakeMembers(set())

    result = await _delete_class()(_factory(uows, members))(999, actor="treasurer")

    assert result is None
    assert members.deleted == []
    assert not uows[0].committed
