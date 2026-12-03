from typing import Annotated, cast

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from mesl_finance.auth.application.resolve_caller import ResolveCaller
from mesl_finance.auth.domain.principal import Caller
from mesl_finance.shared.errors import Forbidden, InvalidToken

_bearer = HTTPBearer(
    auto_error=False,
    bearerFormat="JWT",
    description="Campus OIDC access token (RS256), verified against the issuer's JWKS."
    " Roles come from the configured project claim: a `treasurer` may call every route,"
    " a `member` may call only `/me/*`.",
)


async def current_member(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> Caller:
    """The authenticated caller, any finance role (issue #16, stage 3)."""
    if credentials is None:
        raise InvalidToken
    resolver = cast(ResolveCaller, request.app.state.resolve_caller)
    return await resolver(credentials.credentials)


async def current_actor(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> str:
    """The authenticated treasurer's finance member id, used as the database actor."""
    caller = await current_member(request, credentials)
    if not caller.is_treasurer:
        raise Forbidden
    return caller.member_id
