"""Every API error is translated to an RFC 9457 problem+json body."""

from typing import Any

from httpx import AsyncClient

from tests.conftest import TestDb, idempotent

DEPOSIT = {"amount": 100, "occurred_on": "2026-02-01", "source": "other"}


def assert_problem(response: Any, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def test_a_missing_bearer_is_problem_json_with_code_and_type(
    client: AsyncClient, db: TestDb
) -> None:
    response = await client.get("/api/v1/members")

    assert_problem(response, 401, "invalid_token")
    assert response.headers["www-authenticate"] == "Bearer"
    body = response.json()
    assert body["type"] == "urn:mesl:problem:invalid_token"
    assert body["title"] == "Missing, expired or invalid token"
    assert body["status"] == 401


async def test_a_request_validation_error_is_problem_json_with_field_errors(
    client: AsyncClient, auth: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/deposits",
        json={"amount": "not-an-integer"},
        headers=idempotent(auth, "invalid-deposit-body"),
    )

    assert_problem(response, 422, "validation_error")
    assert any(error["loc"] == ["body", "amount"] for error in response.json()["errors"])


async def test_an_unknown_route_is_a_problem_json_404(client: AsyncClient) -> None:
    response = await client.get("/api/v1/no-such-route")

    assert_problem(response, 404, "not_found")
    assert response.json()["title"] == "Not Found"


async def test_a_wrong_method_is_a_problem_json_405(client: AsyncClient) -> None:
    response = await client.delete("/api/v1/health")

    assert_problem(response, 405, "method_not_allowed")
    assert response.headers["allow"] == "GET"
    assert response.json()["title"] == "Method Not Allowed"


async def test_a_rule_violation_is_a_problem_json_409(
    client: AsyncClient, lab: TestDb, auth: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/deposits",
        json={**DEPOSIT, "occurred_on": "2025-12-31"},
        headers=idempotent(auth, "deposit-before-tenure"),
    )

    assert_problem(response, 409, "date_before_tenure")
    assert response.json()["type"] == "urn:mesl:problem:date_before_tenure"
