from __future__ import annotations

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient

from tests.auth.oidc_support import OIDC_ORG_ID, OIDCProvider
from tests.conftest import ACTOR, TestDb, idempotent


def assert_problem(response: Any, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def member_count(db: TestDb) -> int:
    return int(await db.owner.fetchval("SELECT count(*) FROM members"))


async def identity_count(db: TestDb) -> int:
    return int(await db.owner.fetchval("SELECT count(*) FROM member_identities"))


async def test_a_valid_access_token_yields_its_principal(
    client: AsyncClient, oidc_provider: OIDCProvider
) -> None:
    response = await client.get("/api/v1/members", headers=oidc_provider.authorization())

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("token_options", "problem"),
    [
        ({"issuer": "https://other.example"}, "invalid_token"),
        ({"audience": "another-project"}, "invalid_token"),
        ({"expires_in": -1}, "invalid_token"),
    ],
)
async def test_invalid_issuer_audience_or_expiry_is_401(
    client: AsyncClient,
    oidc_provider: OIDCProvider,
    token_options: dict[str, Any],
    problem: str,
) -> None:
    valid = await client.get("/api/v1/members", headers=oidc_provider.authorization())
    assert valid.status_code == 200

    response = await client.get(
        "/api/v1/members", headers=oidc_provider.authorization(**token_options)
    )

    assert_problem(response, 401, problem)


async def test_a_token_signed_by_another_key_is_rejected(
    client: AsyncClient, oidc_provider: OIDCProvider
) -> None:
    valid = await client.get("/api/v1/members", headers=oidc_provider.authorization())
    assert valid.status_code == 200

    token = oidc_provider.token(signing_key=oidc_provider.other_private_key)

    response = await client.get("/api/v1/members", headers={"Authorization": f"Bearer {token}"})

    assert_problem(response, 401, "invalid_token")


@pytest.mark.parametrize("missing_claim", ["sub", "exp"])
async def test_a_token_without_sub_or_exp_is_rejected(
    client: AsyncClient, oidc_provider: OIDCProvider, missing_claim: str
) -> None:
    valid = await client.get("/api/v1/members", headers=oidc_provider.authorization())
    assert valid.status_code == 200

    token = oidc_provider.token(
        include_sub=missing_claim != "sub", include_exp=missing_claim != "exp"
    )

    response = await client.get("/api/v1/members", headers={"Authorization": f"Bearer {token}"})

    assert_problem(response, 401, "invalid_token")


async def test_roles_come_from_the_configured_project_scoped_claim(
    client: AsyncClient, oidc_provider: OIDCProvider
) -> None:
    response = await client.get("/api/v1/members", headers=oidc_provider.authorization())

    assert response.status_code == 200


async def test_a_token_with_no_finance_role_is_forbidden_without_provisioning(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    before_members = await member_count(db)
    before_identities = await identity_count(db)

    response = await client.get(
        "/api/v1/members", headers=oidc_provider.authorization(subject="no-role", role=None)
    )

    assert_problem(response, 403, "forbidden")
    assert await member_count(db) == before_members
    assert await identity_count(db) == before_identities


async def test_an_existing_identity_resolves_to_its_member_id_as_text(
    client: AsyncClient, lab: TestDb, auth: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/deposits",
        json={"amount": 100, "occurred_on": "2026-02-01", "source": "other"},
        headers=idempotent(auth, "oidc-actor-id"),
    )

    assert response.status_code == 201
    recorded_by = await lab.owner.fetchval(
        "SELECT recorded_by FROM ledger_transactions WHERE id = $1", response.json()["id"]
    )
    assert recorded_by == ACTOR


async def test_a_first_login_provisions_one_member_and_one_identity(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    before_members = await member_count(db)
    before_identities = await identity_count(db)

    response = await client.get(
        "/api/v1/members",
        headers=oidc_provider.authorization(subject="jit-first", role="member"),
    )

    assert_problem(response, 403, "forbidden")
    member = await db.owner.fetchrow("SELECT id, name FROM members WHERE name = 'Member jit-first'")
    assert member is not None
    assert await member_count(db) == before_members + 1
    assert await identity_count(db) == before_identities + 1
    assert (
        await db.owner.fetchval(
            "SELECT member_id FROM member_identities WHERE issuer = $1 AND subject = $2",
            oidc_provider.issuer,
            "jit-first",
        )
        == member["id"]
    )
    assert (
        await db.owner.fetchval(
            "SELECT count(*) FROM membership_periods WHERE member_id = $1", member["id"]
        )
        == 0
    )


async def test_a_second_login_reuses_the_provisioned_member(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    headers = oidc_provider.authorization(subject="jit-reuse", role="member")

    first = await client.get("/api/v1/members", headers=headers)
    first_count = await member_count(db)
    second = await client.get("/api/v1/members", headers=headers)

    assert_problem(first, 403, "forbidden")
    assert_problem(second, 403, "forbidden")
    assert await member_count(db) == first_count
    assert oidc_provider.userinfo_subjects.count("jit-reuse") == 1


async def test_a_missing_profile_name_is_forbidden_profile_incomplete(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    before = await member_count(db)

    response = await client.get(
        "/api/v1/members",
        headers=oidc_provider.authorization(subject="profile-incomplete"),
    )

    assert_problem(response, 403, "profile_incomplete")
    assert await member_count(db) == before


async def test_a_failed_userinfo_is_upstream_unavailable(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    before = await member_count(db)

    response = await client.get(
        "/api/v1/members",
        headers=oidc_provider.authorization(subject="userinfo-unavailable"),
    )

    assert_problem(response, 503, "upstream_unavailable")
    assert await member_count(db) == before


@pytest.mark.parametrize("subject", ["userinfo-mismatched-sub", "userinfo-missing-sub"])
async def test_userinfo_must_match_the_verified_subject(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider, subject: str
) -> None:
    before_members = await member_count(db)
    before_identities = await identity_count(db)

    response = await client.get(
        "/api/v1/members", headers=oidc_provider.authorization(subject=subject)
    )

    assert_problem(response, 503, "upstream_unavailable")
    assert await member_count(db) == before_members
    assert await identity_count(db) == before_identities


async def test_a_concurrent_duplicate_provision_resolves_to_the_winner(
    client: AsyncClient, db: TestDb, oidc_provider: OIDCProvider
) -> None:
    headers = oidc_provider.authorization(subject="jit-concurrent", role="member")

    responses = await asyncio.gather(
        client.get("/api/v1/members", headers=headers),
        client.get("/api/v1/members", headers=headers),
    )

    assert [response.status_code for response in responses] == [403, 403]
    assert (
        await db.owner.fetchval(
            "SELECT count(*) FROM member_identities WHERE issuer = $1 AND subject = $2",
            oidc_provider.issuer,
            "jit-concurrent",
        )
        == 1
    )
    assert (
        await db.owner.fetchval("SELECT count(*) FROM members WHERE name = 'Member jit-concurrent'")
        == 1
    )


async def test_the_local_login_route_is_gone(client: AsyncClient) -> None:
    response = await client.post("/api/v1/auth/login", json={"username": "x", "password": "y"})

    assert response.status_code == 404


async def test_a_treasurer_token_reaches_a_read(
    client: AsyncClient, oidc_provider: OIDCProvider
) -> None:
    response = await client.get("/api/v1/members", headers=oidc_provider.authorization())

    assert response.status_code == 200


async def test_a_member_token_is_forbidden_on_reads_and_writes(
    client: AsyncClient, lab: TestDb, oidc_provider: OIDCProvider
) -> None:
    headers = oidc_provider.authorization(subject="member-role", role="member")

    read = await client.get("/api/v1/members", headers=headers)
    write = await client.post(
        "/api/v1/deposits",
        json={"amount": 100, "occurred_on": "2026-02-01", "source": "other"},
        headers=idempotent(headers, "member-role-write"),
    )

    assert_problem(read, 403, "forbidden")
    assert_problem(write, 403, "forbidden")
    assert await lab.owner.fetchval("SELECT count(*) FROM ledger_transactions") == 0


async def test_a_treasurer_write_records_the_finance_member_id(
    client: AsyncClient, lab: TestDb, auth: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/deposits",
        json={"amount": 100, "occurred_on": "2026-02-01", "source": "other"},
        headers=idempotent(auth, "oidc-recorded-by"),
    )

    assert response.status_code == 201
    assert (
        await lab.owner.fetchval(
            "SELECT recorded_by FROM ledger_transactions WHERE id = $1", response.json()["id"]
        )
        == ACTOR
    )


async def test_post_members_requires_and_links_iam_subject(
    client: AsyncClient,
    db: TestDb,
    oidc_provider: OIDCProvider,
    auth: dict[str, str],
) -> None:
    missing_subject = await client.post(
        "/api/v1/members", json={"name": "Missing subject"}, headers=auth
    )
    assert_problem(missing_subject, 422, "validation_error")

    response = await client.post(
        "/api/v1/members",
        json={"name": "New person", "iam_subject": "linked-idp-subject"},
        headers=auth,
    )

    assert response.status_code == 201
    assert (
        await db.owner.fetchval(
            "SELECT count(*) FROM member_identities WHERE issuer = $1 AND subject = $2",
            oidc_provider.issuer,
            "linked-idp-subject",
        )
        == 1
    )


async def test_post_members_with_a_taken_subject_is_409(
    client: AsyncClient, oidc_provider: OIDCProvider, auth: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/members",
        json={"name": "Duplicate person", "iam_subject": "treasurer-subject"},
        headers=auth,
    )

    assert_problem(response, 409, "unique")


async def test_a_read_creates_no_rows(
    client: AsyncClient, db: TestDb, auth: dict[str, str]
) -> None:
    before = (
        await member_count(db),
        await identity_count(db),
        int(await db.owner.fetchval("SELECT count(*) FROM membership_periods")),
    )

    assert (await client.get("/api/v1/members", headers=auth)).status_code == 200
    assert (await client.get("/api/v1/members", headers=auth)).status_code == 200
    after = (
        await member_count(db),
        await identity_count(db),
        int(await db.owner.fetchval("SELECT count(*) FROM membership_periods")),
    )

    assert after == before


async def test_a_role_from_another_project_claim_is_ignored(
    client: AsyncClient, oidc_provider: OIDCProvider
) -> None:
    other_project_claim = "urn:zitadel:iam:org:project:401793183572372311:roles"
    token = oidc_provider.token(roles_claim=other_project_claim)

    response = await client.get("/api/v1/members", headers={"Authorization": f"Bearer {token}"})

    assert_problem(response, 403, "forbidden")


async def test_a_role_granted_by_another_org_is_ignored(
    client: AsyncClient, oidc_provider: OIDCProvider
) -> None:
    response = await client.get(
        "/api/v1/members",
        headers=oidc_provider.authorization(org_id="999999999999999999"),
    )

    assert_problem(response, 403, "forbidden")


async def test_the_generic_roles_claim_is_not_read(
    client: AsyncClient, oidc_provider: OIDCProvider
) -> None:
    token = oidc_provider.token(
        role=None, generic_roles={"treasurer": {OIDC_ORG_ID: "mesl.example"}}
    )

    response = await client.get("/api/v1/members", headers={"Authorization": f"Bearer {token}"})

    assert_problem(response, 403, "forbidden")


@pytest.mark.parametrize("role_value", [{"treasurer": True}, ["treasurer"]])
async def test_a_role_entry_without_org_information_is_refused(
    client: AsyncClient, oidc_provider: OIDCProvider, role_value: Any
) -> None:
    response = await client.get(
        "/api/v1/members",
        headers=oidc_provider.authorization(role_value=role_value),
    )

    assert_problem(response, 403, "forbidden")
