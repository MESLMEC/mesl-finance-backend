"""Unit tests for the MoveIdentity use case (issue #16, stage 2).

Approved brief (user: "6. allow delete cors. rest as suggested."):
- `POST /api/v1/members/{member_id}/identities/move` takes `{issuer, subject}`
  and re-points that identity to the member in the URL;
- an identity already on the target is a no-op (same answer, no write);
- an unknown identity or an unknown target member is reported missing and
  writes nothing;
- the move is DELETE + INSERT in ONE transaction, because `member_identities`
  carries no UPDATE grant (D-192 Q5=b).

These tests pin the use-case API /code must provide:
    MoveIdentityCommand(issuer: str, subject: str)
    MoveIdentity(unit_of_work)(target_member_id, command, actor)
        -> IdentityView | None          # None = identity or target missing
    IdentityView(member_id, issuer, subject) in
    mesl_finance.members.domain.identity.

The slices declare their own repositories (D-085): the fakes below implement
only what this use case needs (`MemberRepository.get`,
`MemberIdentityRepository.member_id_for/move`). Imports are lazy, like the
other use-case tests (D-069), so a missing module fails one test at a time
instead of breaking collection.
"""

from importlib import import_module
from types import ModuleType, TracebackType
from typing import Any, Self

import pytest

ISSUER = "https://idp.example"
SUBJECT = "student-42"


def _module(name: str) -> ModuleType:
    try:
        return import_module(name)
    except ModuleNotFoundError:
        pytest.fail(f"{name} does not exist yet")


def _move_class() -> Any:
    return vars(_module("mesl_finance.members.application.move_identity"))["MoveIdentity"]


def _move_command() -> Any:
    return vars(_module("mesl_finance.members.application.move_identity"))["MoveIdentityCommand"]


def _identity_view() -> Any:
    return vars(_module("mesl_finance.members.domain.identity"))["IdentityView"]


class FakeMembers:
    def __init__(self, existing: set[int]) -> None:
        self.existing = set(existing)

    async def get(self, member_id: int) -> Any | None:
        return {"id": member_id} if member_id in self.existing else None


class FakeIdentities:
    def __init__(self, owners: dict[tuple[str, str], int] | None = None) -> None:
        self.owners = dict(owners or {})
        self.moves: list[tuple[str, str, int]] = []

    async def member_id_for(self, issuer: str, subject: str) -> int | None:
        return self.owners.get((issuer, subject))

    async def move(self, issuer: str, subject: str, member_id: int) -> Any:
        self.owners[(issuer, subject)] = member_id
        self.moves.append((issuer, subject, member_id))
        return _identity_view()(member_id=member_id, issuer=issuer, subject=subject)


class FakeUow:
    def __init__(self, actor: str, members: FakeMembers, identities: FakeIdentities) -> None:
        self.actor = actor
        self.members = members
        self.identities = identities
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


def _factory(uows: list[FakeUow], members: FakeMembers, identities: FakeIdentities) -> Any:
    def factory(actor: str) -> FakeUow:
        uows.append(FakeUow(actor, members, identities))
        return uows[-1]

    return factory


async def test_a_move_repoints_the_identity_and_commits_once() -> None:
    uows: list[FakeUow] = []
    members = FakeMembers({7})
    identities = FakeIdentities({(ISSUER, SUBJECT): 2})

    result = await _move_class()(_factory(uows, members, identities))(
        7,
        _move_command()(issuer=ISSUER, subject=SUBJECT),
        actor="treasurer",
    )

    assert len(uows) == 1
    uow = uows[0]
    assert uow.actor == "treasurer"
    assert uow.committed
    assert identities.moves == [(ISSUER, SUBJECT, 7)]
    assert (result.member_id, result.issuer, result.subject) == (7, ISSUER, SUBJECT)


async def test_an_unknown_identity_is_reported_missing() -> None:
    uows: list[FakeUow] = []
    members = FakeMembers({7})
    identities = FakeIdentities()

    result = await _move_class()(_factory(uows, members, identities))(
        7,
        _move_command()(issuer=ISSUER, subject="never-seen"),
        actor="treasurer",
    )

    assert result is None
    assert identities.moves == []
    assert not uows[0].committed


async def test_an_identity_already_on_the_target_is_a_no_op() -> None:
    uows: list[FakeUow] = []
    members = FakeMembers({7})
    identities = FakeIdentities({(ISSUER, SUBJECT): 7})

    result = await _move_class()(_factory(uows, members, identities))(
        7,
        _move_command()(issuer=ISSUER, subject=SUBJECT),
        actor="treasurer",
    )

    assert identities.moves == []
    assert (result.member_id, result.issuer, result.subject) == (7, ISSUER, SUBJECT)


async def test_an_unknown_target_member_is_reported_missing() -> None:
    uows: list[FakeUow] = []
    members = FakeMembers(set())
    identities = FakeIdentities({(ISSUER, SUBJECT): 2})

    result = await _move_class()(_factory(uows, members, identities))(
        999,
        _move_command()(issuer=ISSUER, subject=SUBJECT),
        actor="treasurer",
    )

    assert result is None
    assert identities.moves == []
    assert identities.owners == {(ISSUER, SUBJECT): 2}
    assert not uows[0].committed
