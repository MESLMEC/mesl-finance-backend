r"""Contract tests for issue #16, stage 0: the `member_identities` mapping table.

Migration 0004 (`db/sql/0004_member_identities.sql`) adds:

    member_identities(member_id bigint NOT NULL REFERENCES members(id),
                      issuer text, subject text, PRIMARY KEY (issuer, subject))

plus blank-value CHECKs, an index on `member_id`, `SELECT, INSERT, DELETE` for `labapp`,
and `GRANT DELETE ON members TO labapp` (stage 2 removes an empty duplicate member).

The pair `(issuer, subject)` is the identity. One member may hold many rows and two members
may share an issuer; there is deliberately NO `UNIQUE (member_id, issuer)` (approved Q4=a).
Moving an identity is DELETE + INSERT, so `labapp` has no UPDATE grant.

Before 0004 every test here is red because the table does not exist yet
(`UndefinedTableError`). The error classes are the ones asyncpg exports
(`.venv/lib/python*/site-packages/asyncpg/exceptions/__init__.py`): 23505
`UniqueViolationError`, 23514 `CheckViolationError`, 23503 `ForeignKeyViolationError`,
42501 `InsufficientPrivilegeError`.
"""

from __future__ import annotations

import asyncpg
import pytest

from tests.conftest import TestDb

ISSUER = "https://idp.example.test"
OTHER_ISSUER = "https://other-idp.example.test"


async def _member(db: TestDb, name: str = "Rafi") -> int:
    """A member for an identity to point at; `labapp` has INSERT on members."""
    member_id = await db.app.fetchval("INSERT INTO members (name) VALUES ($1) RETURNING id", name)
    assert isinstance(member_id, int)
    return member_id


async def _link(db: TestDb, member_id: int, issuer: str, subject: str) -> None:
    await db.app.execute(
        "INSERT INTO member_identities (member_id, issuer, subject) VALUES ($1, $2, $3)",
        member_id,
        issuer,
        subject,
    )


async def test_labapp_selects_inserts_and_deletes_an_identity(db: TestDb) -> None:
    """The 0004 grant: the app role reads its own rows, links one, and unlinks it."""
    member_id = await _member(db)
    await _link(db, member_id, ISSUER, "subject-1")

    row = await db.app.fetchrow("SELECT member_id, issuer, subject FROM member_identities")
    assert row is not None
    assert (row["member_id"], row["issuer"], row["subject"]) == (member_id, ISSUER, "subject-1")

    await db.app.execute(
        "DELETE FROM member_identities WHERE issuer = $1 AND subject = $2", ISSUER, "subject-1"
    )
    assert await db.app.fetchval("SELECT count(*) FROM member_identities") == 0


async def test_labapp_may_not_update_an_identity(db: TestDb) -> None:
    """No UPDATE grant: a move is DELETE + INSERT, never an in-place rewrite."""
    keeper = await _member(db, "Rafi")
    other = await _member(db, "Mim")
    await _link(db, keeper, ISSUER, "subject-1")

    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="permission denied"):
        await db.app.execute(
            "UPDATE member_identities SET member_id = $1 WHERE issuer = $2 AND subject = $3",
            other,
            ISSUER,
            "subject-1",
        )
    assert await db.app.fetchval("SELECT member_id FROM member_identities") == keeper


async def test_a_duplicate_identity_is_refused(db: TestDb) -> None:
    """One `(issuer, subject)` belongs to exactly one member."""
    first = await _member(db, "Rafi")
    second = await _member(db, "Mim")
    await _link(db, first, ISSUER, "subject-1")

    with pytest.raises(asyncpg.UniqueViolationError, match="member_identities_pkey"):
        await _link(db, second, ISSUER, "subject-1")


async def test_one_member_may_hold_many_identities(db: TestDb) -> None:
    """A provider switch adds a row for the same member; it never duplicates the member."""
    member_id = await _member(db)
    await _link(db, member_id, ISSUER, "subject-1")
    await _link(db, member_id, OTHER_ISSUER, "subject-2")

    assert (
        await db.app.fetchval(
            "SELECT count(*) FROM member_identities WHERE member_id = $1", member_id
        )
        == 2
    )


async def test_two_members_may_share_an_issuer(db: TestDb) -> None:
    """Only the subject is unique inside an issuer; two people share the same IdP."""
    first = await _member(db, "Rafi")
    second = await _member(db, "Mim")
    await _link(db, first, ISSUER, "subject-1")
    await _link(db, second, ISSUER, "subject-2")

    assert await db.app.fetchval("SELECT count(*) FROM member_identities") == 2


async def test_an_identity_needs_an_existing_member(db: TestDb) -> None:
    """An identity always points at a real finance member."""
    with pytest.raises(asyncpg.ForeignKeyViolationError, match="member_identities_member_id_fkey"):
        await _link(db, 9_999_999, ISSUER, "subject-1")


@pytest.mark.parametrize(
    ("issuer", "subject", "constraint"),
    [
        ("   ", "subject-1", "member_identities_issuer_check"),
        (ISSUER, "   ", "member_identities_subject_check"),
    ],
)
async def test_a_blank_issuer_or_subject_is_refused(
    db: TestDb, issuer: str, subject: str, constraint: str
) -> None:
    """Whitespace is not an identity; the CHECKs own the rule (db/schema.sql style)."""
    member_id = await _member(db)

    with pytest.raises(asyncpg.CheckViolationError, match=constraint):
        await _link(db, member_id, issuer, subject)


async def test_dropping_a_member_with_an_identity_is_refused(db: TestDb) -> None:
    """NO ACTION: the FK blocks removing a member that still has an identity."""
    member_id = await _member(db)
    await _link(db, member_id, ISSUER, "subject-1")

    with pytest.raises(asyncpg.ForeignKeyViolationError, match="member_identities_member_id_fkey"):
        await db.app.execute("DELETE FROM members WHERE id = $1", member_id)
    assert await db.app.fetchval("SELECT count(*) FROM members WHERE id = $1", member_id) == 1


async def test_labapp_may_delete_an_unreferenced_member(db: TestDb) -> None:
    """The 0004 grant on members: stage 2 can remove a duplicate nobody references."""
    member_id = await _member(db)

    await db.app.execute("DELETE FROM members WHERE id = $1", member_id)
    assert await db.app.fetchval("SELECT count(*) FROM members") == 0
