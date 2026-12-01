"""API tests for identity repair (issue #16, stage 2).

Approved brief (user: "6. allow delete cors. rest as suggested."):
- `POST /api/v1/members/{member_id}/identities/move` body `{issuer, subject}`
  -> 200 `{issuer, subject, member_id}` (the target is the URL member); an
  identity already on the target is a 200 no-op; an unknown identity or an
  unknown target member is 404 `not_found`; a blank pair is 422
  `validation_failed`;
- `GET /api/v1/members/{member_id}/identities` -> 200 `[{issuer, subject}]`,
  `[]` when none, 404 for an unknown member;
- `DELETE /api/v1/members/{member_id}` -> 200 `{id}`; a member with any
  stored reference (identity, period, adjustment, ledger row, asset event or
  handover snapshot) is 409 `rule_violation` and the detail names the
  blocking table; unknown member 404;
- both write routes are treasurer-only: a `member`-role token is 403 and
  writes nothing (B-01, D-195).

Database facts these tests rely on (read this session):
- `member_identities` is keyed by `(issuer, subject)` and `labapp` has
  SELECT, INSERT, DELETE plus DELETE on members (db/sql/0004_member_identities.sql);
- the seven `REFERENCES members(id)` foreign keys are `membership_periods`
  (:97), `member_adjustments` (:131), `ledger_transactions` (:254),
  `asset_events` (:662), `tenure_member_snapshots` (:865) and
  `tenure_holding_snapshots` (:885), plus `member_identities`;
- the guards on those tables are irrelevant to this step's DELETE (it must
  refuse first), so the reference seeds disable the table's USER triggers;
- the `lab` fixture opens tenure 1 and three envelopes; every deposit test
  body follows tests/ledger/api/test_deposits_api.py.

Library APIs used, all verified in installed source this session:
- `httpx.AsyncClient.get/post/delete` (httpx 0.28.1,
  .venv/lib/python3.15/site-packages/httpx/_client.py:1485,1751,1838,1868);
- `asyncpg.Connection.fetchrow/fetchval/execute`
  (asyncpg-stubs 0.32.0,
  .venv/lib/python3.15/site-packages/asyncpg-stubs/connection.pyi:145,236-266);
- `pytest.mark.parametrize` (pytest 9.1.1,
  .venv/lib/python3.15/site-packages/_pytest/python.py:1231);
- the real `client` / `lab` / `auth` / `db` / `oidc_provider` fixtures from
  tests/conftest.py.
"""

from typing import Any

import pytest
from httpx import AsyncClient

from tests.auth.oidc_support import OIDCProvider
from tests.conftest import TestDb, idempotent, new_iam_subject

IDENTITY_FIELDS = {"issuer", "subject"}
MOVED_FIELDS = {"issuer", "subject", "member_id"}


def assert_problem(response: Any, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def create_member(
    client: AsyncClient,
    auth: dict[str, str],
    *,
    name: str = "Ayesha",
    subject: str | None = None,
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/members",
        json={"name": name, "iam_subject": subject or new_iam_subject()},
        headers=auth,
    )
    assert response.status_code == 201
    return response.json()


async def bare_member(db: TestDb) -> int:
    """A member with no identity row, for the reference-pre-check cases."""
    return int(
        await db.owner.fetchval("INSERT INTO members(name) VALUES ('Duplicate') RETURNING id")
    )


async def member_count(db: TestDb) -> Any:
    return await db.owner.fetchval("SELECT count(*) FROM members")


async def identity_count(db: TestDb) -> Any:
    return await db.owner.fetchval("SELECT count(*) FROM member_identities")


async def identity_owner(db: TestDb, issuer: str, subject: str) -> Any:
    return await db.owner.fetchval(
        "SELECT member_id FROM member_identities WHERE issuer = $1 AND subject = $2",
        issuer,
        subject,
    )


async def move(
    client: AsyncClient,
    headers: dict[str, str],
    member_id: int,
    issuer: str,
    subject: str,
) -> Any:
    return await client.post(
        f"/api/v1/members/{member_id}/identities/move",
        json={"issuer": issuer, "subject": subject},
        headers=headers,
    )


# ---- move ------------------------------------------------------------------


async def test_moving_an_identity_repoints_a_login(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    oidc_provider: OIDCProvider,
    lab: TestDb,
) -> None:
    keeper = await create_member(client, auth, name="Keeper", subject="move-keeper")
    duplicate = await create_member(client, auth, name="Duplicate", subject="move-duplicate")
    before = await member_count(db)

    response = await move(client, auth, keeper["id"], oidc_provider.issuer, "move-duplicate")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == MOVED_FIELDS
    assert body == {
        "issuer": oidc_provider.issuer,
        "subject": "move-duplicate",
        "member_id": keeper["id"],
    }
    assert await identity_owner(db, oidc_provider.issuer, "move-duplicate") == keeper["id"]
    assert await member_count(db) == before

    # The same IdP subject now logs in AS THE KEEPER: a write is recorded by
    # the keeper's member id and no new member is provisioned.
    moved_login = oidc_provider.authorization(subject="move-duplicate")
    deposit = await client.post(
        "/api/v1/deposits",
        json={"amount": 100, "occurred_on": "2026-02-01", "source": "other"},
        headers=idempotent(moved_login, "moved-identity-login"),
    )
    assert deposit.status_code == 201
    recorded_by = await db.owner.fetchval(
        "SELECT recorded_by FROM ledger_transactions WHERE id = $1", deposit.json()["id"]
    )
    assert recorded_by == str(keeper["id"])
    assert await member_count(db) == before
    assert duplicate["id"] != keeper["id"]


async def test_the_move_is_idempotent_when_already_on_the_target(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    oidc_provider: OIDCProvider,
) -> None:
    keeper = await create_member(client, auth, name="Keeper", subject="keep-me")
    await create_member(client, auth, name="Duplicate", subject="move-me")

    first = await move(client, auth, keeper["id"], oidc_provider.issuer, "move-me")
    second = await move(client, auth, keeper["id"], oidc_provider.issuer, "move-me")

    assert (first.status_code, second.status_code) == (200, 200)
    rows = await db.owner.fetchval(
        "SELECT count(*) FROM member_identities WHERE issuer = $1 AND subject = $2",
        oidc_provider.issuer,
        "move-me",
    )
    assert rows == 1
    assert await identity_owner(db, oidc_provider.issuer, "move-me") == keeper["id"]


async def test_an_unknown_identity_is_404_and_writes_nothing(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    oidc_provider: OIDCProvider,
) -> None:
    keeper = await create_member(client, auth, name="Keeper", subject="keep-me")
    before = await identity_count(db)

    response = await move(client, auth, keeper["id"], oidc_provider.issuer, "ghost-subject")

    assert_problem(response, 404, "not_found")
    assert "ghost-subject" in response.json()["detail"]
    assert await identity_count(db) == before


async def test_an_unknown_target_member_is_404(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    oidc_provider: OIDCProvider,
) -> None:
    duplicate = await create_member(client, auth, name="Duplicate", subject="move-me")

    response = await move(client, auth, 999, oidc_provider.issuer, "move-me")

    assert_problem(response, 404, "not_found")
    assert "999" in response.json()["detail"]
    assert await identity_owner(db, oidc_provider.issuer, "move-me") == duplicate["id"]


@pytest.mark.parametrize(
    ("issuer", "subject"),
    [("   ", "some-subject"), ("some-issuer", "\t \n")],
    ids=["blank-issuer", "blank-subject"],
)
async def test_a_blank_issuer_or_subject_is_422_validation_failed(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    issuer: str,
    subject: str,
) -> None:
    keeper = await create_member(client, auth, name="Keeper")
    before = await identity_count(db)

    response = await move(client, auth, keeper["id"], issuer, subject)

    assert_problem(response, 422, "validation_failed")
    assert await identity_count(db) == before


async def test_a_member_token_cannot_move_an_identity(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    oidc_provider: OIDCProvider,
) -> None:
    keeper = await create_member(client, auth, name="Keeper", subject="keep-me")
    duplicate = await create_member(client, auth, name="Duplicate", subject="move-me")

    response = await move(
        client,
        oidc_provider.authorization(subject="move-me", role="member"),
        keeper["id"],
        oidc_provider.issuer,
        "move-me",
    )

    assert_problem(response, 403, "forbidden")
    assert await identity_owner(db, oidc_provider.issuer, "move-me") == duplicate["id"]


# ---- delete ----------------------------------------------------------------


async def test_the_repair_flow_ends_with_the_duplicate_deleted(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    oidc_provider: OIDCProvider,
) -> None:
    keeper = await create_member(client, auth, name="Keeper", subject="keep-me")
    duplicate = await create_member(client, auth, name="Duplicate", subject="move-me")
    before = await member_count(db)

    moved = await move(client, auth, keeper["id"], oidc_provider.issuer, "move-me")
    assert moved.status_code == 200

    response = await client.delete(f"/api/v1/members/{duplicate['id']}", headers=auth)

    assert response.status_code == 200
    assert response.json() == {"id": duplicate["id"]}
    assert await member_count(db) == before - 1
    assert await identity_owner(db, oidc_provider.issuer, "move-me") == keeper["id"]
    assert (
        await db.owner.fetchval("SELECT count(*) FROM members WHERE id = $1", duplicate["id"]) == 0
    )


async def test_a_member_holding_an_identity_cannot_be_deleted(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
) -> None:
    member = await create_member(client, auth, name="Duplicate", subject="still-linked")

    response = await client.delete(f"/api/v1/members/{member['id']}", headers=auth)

    assert_problem(response, 409, "rule_violation")
    assert "member_identities" in response.json()["detail"]
    assert await db.owner.fetchval("SELECT count(*) FROM members WHERE id = $1", member["id"]) == 1


async def _with_disabled_triggers(db: TestDb, table: str, sql: str, *args: Any) -> None:
    """The seed only needs the row to exist; the table's guards are not the subject."""
    await db.owner.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
    try:
        await db.owner.execute(sql, *args)
    finally:
        await db.owner.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")


async def _seed_period(db: TestDb, member_id: int) -> None:
    await _with_disabled_triggers(
        db,
        "membership_periods",
        "INSERT INTO membership_periods (member_id, start_date) VALUES ($1, '2026-02-01')",
        member_id,
    )


async def _seed_adjustment(db: TestDb, member_id: int) -> None:
    await _with_disabled_triggers(
        db,
        "member_adjustments",
        "INSERT INTO member_adjustments"
        " (member_id, kind, amount, occurred_on, recorded_by)"
        " VALUES ($1, 'opening', 100, '2026-02-01', 'owner')",
        member_id,
    )


async def _seed_ledger_transaction(db: TestDb, member_id: int) -> None:
    tenure_id = await db.owner.fetchval("SELECT id FROM tenures WHERE closed_on IS NULL")
    await _with_disabled_triggers(
        db,
        "ledger_transactions",
        "INSERT INTO ledger_transactions"
        " (tenure_id, kind, occurred_on, recorded_by, source, member_id)"
        " VALUES ($1, 'deposit', '2026-02-01', 'owner', 'weekly_fee', $2)",
        tenure_id,
        member_id,
    )


async def _seed_asset_event(db: TestDb, member_id: int) -> None:
    asset_id = await db.owner.fetchval(
        "INSERT INTO assets (name, mode, ownership)"
        " VALUES ('Seed asset', 'counted', 'lab') RETURNING id"
    )
    await _with_disabled_triggers(
        db,
        "asset_events",
        "INSERT INTO asset_events"
        " (asset_id, kind, quantity, member_id, occurred_on, recorded_by)"
        " VALUES ($1, 'lent', 1, $2, '2026-02-01', 'owner')",
        asset_id,
        member_id,
    )


async def _seed_member_snapshot(db: TestDb, member_id: int) -> None:
    tenure_id = await db.owner.fetchval("SELECT id FROM tenures WHERE closed_on IS NULL")
    await _with_disabled_triggers(
        db,
        "tenure_member_snapshots",
        "INSERT INTO tenure_member_snapshots"
        " (tenure_id, member_id, as_of, weeks_owed, owed, credits, balance, weeks_overdue)"
        " VALUES ($1, $2, '2026-02-01', 0, 0, 0, 0, 0)",
        tenure_id,
        member_id,
    )


async def _seed_holding_snapshot(db: TestDb, member_id: int) -> None:
    tenure_id = await db.owner.fetchval("SELECT id FROM tenures WHERE closed_on IS NULL")
    asset_id = await db.owner.fetchval(
        "INSERT INTO assets (name, mode, ownership)"
        " VALUES ('Seed asset', 'counted', 'lab') RETURNING id"
    )
    await _with_disabled_triggers(
        db,
        "tenure_holding_snapshots",
        "INSERT INTO tenure_holding_snapshots (tenure_id, asset_id, member_id, quantity)"
        " VALUES ($1, $2, $3, 1)",
        tenure_id,
        asset_id,
        member_id,
    )


@pytest.mark.parametrize(
    ("table", "seed"),
    [
        ("membership_periods", _seed_period),
        ("member_adjustments", _seed_adjustment),
        ("ledger_transactions", _seed_ledger_transaction),
        ("asset_events", _seed_asset_event),
        ("tenure_member_snapshots", _seed_member_snapshot),
        ("tenure_holding_snapshots", _seed_holding_snapshot),
    ],
    ids=[
        "membership-period",
        "member-adjustment",
        "ledger-transaction",
        "asset-event",
        "member-snapshot",
        "holding-snapshot",
    ],
)
async def test_any_stored_reference_blocks_the_delete(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    table: str,
    seed: Any,
    lab: TestDb,
) -> None:
    member_id = await bare_member(db)
    await seed(db, member_id)

    response = await client.delete(f"/api/v1/members/{member_id}", headers=auth)

    assert_problem(response, 409, "rule_violation")
    assert table in response.json()["detail"]
    assert await db.owner.fetchval("SELECT count(*) FROM members WHERE id = $1", member_id) == 1


async def test_an_unknown_member_is_404(
    client: AsyncClient, db: TestDb, auth: dict[str, str]
) -> None:
    member_id = await bare_member(db)
    known = await client.delete(f"/api/v1/members/{member_id}", headers=auth)
    assert known.status_code == 200

    response = await client.delete("/api/v1/members/999", headers=auth)

    assert_problem(response, 404, "not_found")


async def test_a_member_token_cannot_delete(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    oidc_provider: OIDCProvider,
) -> None:
    member = await create_member(client, auth, name="Duplicate", subject="delete-me")

    response = await client.delete(
        f"/api/v1/members/{member['id']}",
        headers=oidc_provider.authorization(subject="delete-me", role="member"),
    )

    assert_problem(response, 403, "forbidden")
    assert await db.owner.fetchval("SELECT count(*) FROM members WHERE id = $1", member["id"]) == 1


# ---- identity read ---------------------------------------------------------


async def test_listing_a_members_identities_names_the_pair(
    client: AsyncClient,
    db: TestDb,
    auth: dict[str, str],
    oidc_provider: OIDCProvider,
) -> None:
    member = await create_member(client, auth, name="Ayesha", subject="listed-subject")

    response = await client.get(f"/api/v1/members/{member['id']}/identities", headers=auth)

    assert response.status_code == 200
    assert response.json() == [{"issuer": oidc_provider.issuer, "subject": "listed-subject"}]
    assert set(response.json()[0]) == IDENTITY_FIELDS

    empty = await client.get(f"/api/v1/members/{await bare_member(db)}/identities", headers=auth)
    assert empty.status_code == 200
    assert empty.json() == []


async def test_listing_identities_of_an_unknown_member_is_404(
    client: AsyncClient, db: TestDb, auth: dict[str, str]
) -> None:
    # Prove the route exists first: an unmatched path is a framework 404 too.
    member = await create_member(client, auth, name="Ayesha")
    known = await client.get(f"/api/v1/members/{member['id']}/identities", headers=auth)
    assert known.status_code == 200

    response = await client.get("/api/v1/members/999/identities", headers=auth)

    assert_problem(response, 404, "not_found")
