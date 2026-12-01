from typing import Annotated, cast

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from mesl_finance.auth.application.resolve_actor import ResolveActor
from mesl_finance.shared.errors import InvalidToken

_bearer = HTTPBearer(auto_error=False)


async def current_actor(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> str:
    """The authenticated treasurer's finance member id, used as the database actor."""
    if credentials is None:
        raise InvalidToken
    resolver = cast(ResolveActor, request.app.state.resolve_actor)
    return await resolver(credentials.credentials)
