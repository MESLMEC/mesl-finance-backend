"""The three /me reads end to end (issue #16, stage 3): read-only self-service.

Approved step brief (the user answered "go", so every labelled suggestion
stands):
- `GET /api/v1/me/standing`, `GET /api/v1/me/transactions` and
  `GET /api/v1/me/loans` are for the caller only: B-01 gives a member their own
  dues, their own fee payments/refunds and the assets they still hold; a
  `member` token reaches these three routes while every existing route stays
  treasurer-only (D-195).
- `/me/standing` is ONE object with the same nine keys as `GET /dues`
  (`member_id`, `member_name`, `is_member_now`, `weeks_owed`, `owed`, `credits`,
  `balance`, `weeks_overdue`, `oldest_unpaid_week`), at the database's own
  `current_date` and without an `as_of` parameter.
- `/me/transactions` is every entry the ledger already links to the caller
  (`entries_current.member_id`), every tenure, in id order, each
  `{id, kind, occurred_on, note, source, amount}` with `amount` the signed net
  effect (+ weekly fee paid, - refund). Adjustments stay inside `credits` in
  `/me/standing`; a fixed amount appears once, as its replacement.
- `/me/loans` is `[{asset_id, asset_name, quantity}]`: the caller's non-zero
  holdings from `who_has_what`, in asset-name order.
- All three are reads: ONE transaction, no commit, nothing written. A treasurer
  token reads its own data too (any finance role), and a first member login is
  provisioned exactly like any other (one member, one identity, no membership
  period).

Database facts these tests rely on (db/schema.sql, read this session):
- `member_standing()` (:582-625) computes every number for every member; the
  read keeps only `who_id`'s row and exposes `who_id`/`who_name` as
  `member_id`/`member_name` (the 7.5 Q3=a naming);
- `entries_current` (:426-430) hides reversals and voided originals and carries
  `member_id` (:254), so a corrected fee is one row: the replacement;
- `asset_holdings()` (:832-842) keeps only non-zero holdings and `who_has_what`
  (:845) orders them by member_name, asset_name (one member = asset name order);
- `weekly_fee` deposits and refunds (member-linked expenses) both carry
  `member_id` (:260-262), which is what the transactions read filters on;
- a rate may start on the current week's Sunday and a period at it
  (`rate_guard` :166-175, `period_guard` :193-218), so one week is owed.

Library APIs used, verified in installed source this session:
- `httpx.AsyncClient.get/post` (httpx 0.28.1,
  .venv/lib/python3.15/site-packages/httpx/_client.py:1751,1838);
- `asyncpg.Connection.fetch/fetchrow/fetchval/execute`
  (asyncpg-stubs 0.32.0,
  .venv/lib/python3.15/site-packages/asyncpg-stubs/connection.pyi:145,213,236);
- `pytest.mark.parametrize` (pytest 9.1.1,
  .venv/lib/python3.15/site-packages/_pytest/python.py:1231);
- the real `client` / `lab` / `auth` / `db` / `oidc_provider` fixtures from
  tests/conftest.py.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient

from tests.auth.oidc_support import OIDCProvider
from tests.conftest import TestDb, idempotent

ME_STANDING = "/api/v1/me/standing"
ME_TRANSACTIONS = "/api/v1/me/transactions"
ME_LOANS = "/api/v1/me/loans"
ME_READS = (ME_STANDING, ME_TRANSACTIONS, ME_LOANS)

STANDING_FIELDS = {
    "member_id",
    "member_name",
    "is_member_now",
    "weeks_owed",
    "owed",
    "credits",
    "balance",
    "weeks_overdue",
    "oldest_unpaid_week",
}
TRANSACTION_FIELDS = {"id", "kind", "occurred_on", "note", "source", "amount"}
LOAN_FIELDS = {"asset_id", "asset_name", "quantity"}

RATE = 20
PAID_ON = "2026-02-01"
FIXED_ON = "2026-02-02"
JOINED_ON = date(2026, 1, 1)

COUNTED_TABLES = (
    "members",
    "member_identities",
    "membership_periods",
    "member_adjustments",
    "fee_rates",
    "shutdown_events",
    "ledger_transactions",
    "ledger_lines",
    "ledger_label_edits",
    "assets",
    "asset_events",
)


def assert_problem(response: Any, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def member_count(db: TestDb) -> int:
    return int(await db.owner.fetchval("SELECT count(*) FROM members"))


async def identity_count(db: TestDb) -> int:
    return int(await db.owner.fetchval("SELECT count(*) FROM member_identities"))


async def linked_member(db: TestDb, oidc_provider: OIDCProvider, name: str, subject: str) -> int:
    """A member whose campus identity resolves to it (an existing login)."""
    member_id = int(
        await db.owner.fetchval("INSERT INTO members (name) VALUES ($1) RETURNING id", name)
    )
    await db.owner.execute(
        "INSERT INTO member_identities (member_id, issuer, subject) VALUES ($1, $2, $3)",
        member_id,
        oidc_provider.issuer,
        subject,
    )
    return member_id


async def plain_member(db: TestDb, name: str) -> int:
    """A member with no identity: only used to prove the caller's filter."""
    return int(await db.owner.fetchval("INSERT INTO members (name) VALUES ($1) RETURNING id", name))


def member_headers(oidc_provider: OIDCProvider, subject: str) -> dict[str, str]:
    return oidc_provider.authorization(subject=subject, role="member")


async def sunday(db: TestDb) -> date:
    week: date = await db.owner.fetchval("SELECT sunday_on_or_before(current_date)")
    return week


async def seed_rate(db: TestDb, effective_from: date, amount: int = RATE) -> None:
    await db.owner.execute(
        "INSERT INTO fee_rates (effective_from, amount, recorded_by) VALUES ($1, $2, $3)",
        effective_from,
        amount,
        "treasurer",
    )


async def start_period(db: TestDb, member_id: int, start_date: date) -> None:
    await db.owner.execute(
        "INSERT INTO membership_periods (member_id, start_date) VALUES ($1, $2)",
        member_id,
        start_date,
    )


async def pay(
    client: AsyncClient, auth: dict[str, str], member_id: int, amount: int, key: str
) -> int:
    response = await client.post(
        "/api/v1/deposits",
        json={
            "amount": amount,
            "occurred_on": PAID_ON,
            "source": "weekly_fee",
            "member_id": member_id,
        },
        headers=idempotent(auth, key),
    )
    assert response.status_code == 201
    return int(response.json()["id"])


async def refund(
    client: AsyncClient, auth: dict[str, str], member_id: int, amount: int, key: str
) -> int:
    response = await client.post(
        "/api/v1/refunds",
        json={"amount": amount, "occurred_on": PAID_ON, "member_id": member_id},
        headers=idempotent(auth, key),
    )
    assert response.status_code == 201
    return int(response.json()["id"])


async def asset(
    client: AsyncClient, auth: dict[str, str], name: str, ownership: str = "lab"
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/assets",
        json={"name": name, "mode": "counted", "ownership": ownership},
        headers=auth,
    )
    assert response.status_code == 201
    body: dict[str, Any] = response.json()
    return body


async def asset_event(
    client: AsyncClient, auth: dict[str, str], asset_id: int, kind: str, **overrides: Any
) -> None:
    body: dict[str, Any] = {"kind": kind, "quantity": 10, "occurred_on": PAID_ON}
    body.update(overrides)
    response = await client.post(f"/api/v1/assets/{asset_id}/events", json=body, headers=auth)
    assert response.status_code == 201


async def snapshot(db: TestDb) -> dict[str, Any]:
    """Every mutable row count plus every envelope balance, to prove a read wrote nothing."""
    counts: dict[str, int] = {}
    for table in COUNTED_TABLES:
        counts[table] = int(await db.owner.fetchval(f"SELECT count(*) FROM {table}"))
    balances = [
        (int(row["id"]), int(row["balance"]))
        for row in await db.owner.fetch("SELECT id, balance FROM envelope_balances ORDER BY id")
    ]
    return {"counts": counts, "balances": balances}


# ---- reach and gating ----------------------------------------------------------


async def test_a_member_token_reaches_all_three_me_reads(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    await linked_member(db, oidc_provider, "Reader", "me-reader")
    headers = member_headers(oidc_provider, "me-reader")

    for path in ME_READS:
        response = await client.get(path, headers=headers)
        assert response.status_code == 200


async def test_a_treasurer_token_reads_its_own_me_data(
    client: AsyncClient, db: TestDb, auth: dict[str, str]
) -> None:
    response = await client.get(ME_STANDING, headers=auth)

    assert response.status_code == 200
    treasurer_id = await db.owner.fetchval(
        "SELECT member_id FROM member_identities WHERE subject = 'treasurer-subject'"
    )
    body: dict[str, Any] = response.json()
    assert body["member_id"] == treasurer_id
    assert body["member_name"] == "Treasurer"


@pytest.mark.parametrize("path", ME_READS)
async def test_me_without_a_token_is_401(client: AsyncClient, path: str) -> None:
    response = await client.get(path)

    assert_problem(response, 401, "invalid_token")


@pytest.mark.parametrize("path", ME_READS)
async def test_a_token_without_a_finance_role_is_403_forbidden(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider, path: str
) -> None:
    before_members = await member_count(db)
    before_identities = await identity_count(db)

    response = await client.get(
        path, headers=oidc_provider.authorization(subject="no-finance-role", role=None)
    )

    assert_problem(response, 403, "forbidden")
    assert await member_count(db) == before_members
    assert await identity_count(db) == before_identities


async def test_a_member_token_is_still_403_on_a_treasurer_route(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    await linked_member(db, oidc_provider, "Member", "me-member-route")

    response = await client.get(
        "/api/v1/members", headers=member_headers(oidc_provider, "me-member-route")
    )

    assert_problem(response, 403, "forbidden")


# ---- /me/standing --------------------------------------------------------------


async def test_me_standing_returns_only_the_callers_row(
    client: AsyncClient, lab: TestDb, oidc_provider: OIDCProvider, auth: dict[str, str]
) -> None:
    caller = await linked_member(lab, oidc_provider, "Caller", "me-standing-caller")
    other = await plain_member(lab, "Other")
    week = await sunday(lab)
    await seed_rate(lab, week)
    await start_period(lab, caller, JOINED_ON)
    await start_period(lab, other, JOINED_ON)
    await pay(client, auth, caller, RATE, "me-standing-pay")

    response = await client.get(
        ME_STANDING, headers=member_headers(oidc_provider, "me-standing-caller")
    )

    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert body["member_id"] == caller
    assert body["member_name"] == "Caller"
    assert (
        body["is_member_now"],
        body["weeks_owed"],
        body["owed"],
        body["credits"],
        body["balance"],
        body["weeks_overdue"],
        body["oldest_unpaid_week"],
    ) == (True, 1, RATE, RATE, 0, 0, None)
    assert other != caller
    assert "Other" not in json.dumps(body)


async def test_me_standing_keys_are_the_dues_overview_keys(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    await linked_member(db, oidc_provider, "Reader", "me-standing-keys")

    response = await client.get(
        ME_STANDING, headers=member_headers(oidc_provider, "me-standing-keys")
    )

    assert response.status_code == 200
    assert set(response.json()) == STANDING_FIELDS


async def test_me_standing_for_a_member_with_no_period_is_zero(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    caller = await linked_member(db, oidc_provider, "Newcomer", "me-standing-newcomer")

    response = await client.get(
        ME_STANDING, headers=member_headers(oidc_provider, "me-standing-newcomer")
    )

    assert response.status_code == 200
    assert response.json() == {
        "member_id": caller,
        "member_name": "Newcomer",
        "is_member_now": False,
        "weeks_owed": 0,
        "owed": 0,
        "credits": 0,
        "balance": 0,
        "weeks_overdue": 0,
        "oldest_unpaid_week": None,
    }


# ---- /me/transactions ----------------------------------------------------------


async def test_me_transactions_list_only_the_callers_entries(
    client: AsyncClient, lab: TestDb, oidc_provider: OIDCProvider, auth: dict[str, str]
) -> None:
    caller = await linked_member(lab, oidc_provider, "Caller", "me-tx-caller")
    other = await plain_member(lab, "Other")
    paid = await pay(client, auth, caller, 100, "me-tx-pay")
    refunded = await refund(client, auth, caller, 40, "me-tx-refund")
    other_paid = await pay(client, auth, other, 30, "me-tx-other-pay")

    response = await client.get(
        ME_TRANSACTIONS, headers=member_headers(oidc_provider, "me-tx-caller")
    )

    assert response.status_code == 200
    rows: list[dict[str, Any]] = response.json()
    assert [row["id"] for row in rows] == [paid, refunded]
    assert other_paid not in [row["id"] for row in rows]


async def test_me_transactions_amount_is_signed(
    client: AsyncClient, lab: TestDb, oidc_provider: OIDCProvider, auth: dict[str, str]
) -> None:
    caller = await linked_member(lab, oidc_provider, "Caller", "me-tx-sign")
    paid = await pay(client, auth, caller, 100, "me-tx-sign-pay")
    refunded = await refund(client, auth, caller, 40, "me-tx-sign-refund")

    response = await client.get(
        ME_TRANSACTIONS, headers=member_headers(oidc_provider, "me-tx-sign")
    )

    assert response.status_code == 200
    rows: list[dict[str, Any]] = response.json()
    assert set(rows[0]) == TRANSACTION_FIELDS
    assert rows[0] == {
        "id": paid,
        "kind": "deposit",
        "occurred_on": PAID_ON,
        "note": "",
        "source": "weekly_fee",
        "amount": 100,
    }
    assert rows[1] == {
        "id": refunded,
        "kind": "expense",
        "occurred_on": PAID_ON,
        "note": "",
        "source": None,
        "amount": -40,
    }


async def test_a_fixed_payment_appears_once_as_the_replacement(
    client: AsyncClient, lab: TestDb, oidc_provider: OIDCProvider, auth: dict[str, str]
) -> None:
    caller = await linked_member(lab, oidc_provider, "Caller", "me-tx-fix")
    paid = await pay(client, auth, caller, 100, "me-tx-fix-pay")
    fixed = await client.post(
        f"/api/v1/entries/{paid}/fix-amount",
        json={"amount": 70, "occurred_on": FIXED_ON, "note": "wrong amount"},
        headers=auth,
    )
    assert fixed.status_code == 201
    replacement = int(fixed.json()["id"])

    response = await client.get(ME_TRANSACTIONS, headers=member_headers(oidc_provider, "me-tx-fix"))

    assert response.status_code == 200
    rows: list[dict[str, Any]] = response.json()
    assert len(rows) == 1
    assert rows[0]["id"] == replacement
    assert rows[0]["amount"] == 70
    assert rows[0]["occurred_on"] == FIXED_ON


async def test_me_transactions_with_none_is_an_empty_list(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    await linked_member(db, oidc_provider, "Reader", "me-tx-empty")

    response = await client.get(
        ME_TRANSACTIONS, headers=member_headers(oidc_provider, "me-tx-empty")
    )

    assert response.status_code == 200
    assert response.json() == []


# ---- /me/loans -----------------------------------------------------------------


async def test_me_loans_list_only_the_callers_holdings(
    client: AsyncClient, lab: TestDb, oidc_provider: OIDCProvider, auth: dict[str, str]
) -> None:
    caller = await linked_member(lab, oidc_provider, "Borrower", "me-loans-caller")
    other = await plain_member(lab, "Other borrower")
    await start_period(lab, caller, JOINED_ON)
    await start_period(lab, other, JOINED_ON)
    alpha = await asset(client, auth, "Alpha Kit")
    zebra = await asset(client, auth, "Zebra Kit")
    other_kit = await asset(client, auth, "Other Kit")
    for thing in (alpha, zebra, other_kit):
        await asset_event(client, auth, int(thing["id"]), "acquired", quantity=5, source="admin")
    await asset_event(client, auth, int(alpha["id"]), "lent", quantity=3, member_id=caller)
    await asset_event(client, auth, int(zebra["id"]), "lent", quantity=1, member_id=caller)
    await asset_event(client, auth, int(other_kit["id"]), "lent", quantity=2, member_id=other)
    await asset_event(client, auth, int(alpha["id"]), "returned", quantity=2, member_id=caller)

    response = await client.get(ME_LOANS, headers=member_headers(oidc_provider, "me-loans-caller"))

    assert response.status_code == 200
    rows: list[dict[str, Any]] = response.json()
    assert rows == [
        {"asset_id": alpha["id"], "asset_name": "Alpha Kit", "quantity": 1},
        {"asset_id": zebra["id"], "asset_name": "Zebra Kit", "quantity": 1},
    ]
    assert all(set(row) == LOAN_FIELDS for row in rows)


async def test_me_loans_with_none_is_an_empty_list(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    await linked_member(db, oidc_provider, "Reader", "me-loans-empty")

    response = await client.get(ME_LOANS, headers=member_headers(oidc_provider, "me-loans-empty"))

    assert response.status_code == 200
    assert response.json() == []


# ---- the whole view ------------------------------------------------------------


async def test_me_reads_write_nothing(
    client: AsyncClient, lab: TestDb, oidc_provider: OIDCProvider, auth: dict[str, str]
) -> None:
    caller = await linked_member(lab, oidc_provider, "Caller", "me-no-writes")
    week = await sunday(lab)
    await seed_rate(lab, week)
    await start_period(lab, caller, JOINED_ON)
    await pay(client, auth, caller, RATE, "me-no-writes-pay")
    thing = await asset(client, auth, "Alpha Kit")
    await asset_event(client, auth, int(thing["id"]), "acquired", quantity=2, source="admin")
    await asset_event(client, auth, int(thing["id"]), "lent", quantity=1, member_id=caller)
    before = await snapshot(lab)
    headers = member_headers(oidc_provider, "me-no-writes")

    for path in ME_READS:
        assert (await client.get(path, headers=headers)).status_code == 200

    assert await snapshot(lab) == before


async def test_a_first_me_login_provisions_one_member_and_one_identity(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    before = await member_count(db)

    response = await client.get(
        ME_STANDING,
        headers=oidc_provider.authorization(subject="first-me-login", role="member"),
    )

    assert response.status_code == 200
    assert await member_count(db) == before + 1
    assert await identity_count(db) == 1
    member = await db.owner.fetchrow("SELECT id, name FROM members")
    assert member is not None
    identity = await db.owner.fetchrow("SELECT member_id, subject FROM member_identities")
    assert identity is not None
    body: dict[str, Any] = response.json()
    assert identity["subject"] == "first-me-login"
    assert identity["member_id"] == member["id"]
    assert body["member_id"] == member["id"]
    assert body["member_name"] == "Member first-me-login"
    assert body["is_member_now"] is False
    assert await db.owner.fetchval("SELECT count(*) FROM membership_periods") == 0
