"""The app factory serves protected routes under the /api/v1 prefix."""

from httpx import AsyncClient


async def test_a_protected_route_lives_under_the_api_prefix(
    client: AsyncClient, auth: dict[str, str]
) -> None:
    response = await client.get("/api/v1/members", headers=auth)

    assert response.status_code == 200


async def test_the_unprefixed_legacy_login_path_is_gone(client: AsyncClient) -> None:
    response = await client.post("/auth/login", json={"username": "legacy", "password": "legacy"})

    assert response.status_code == 404
