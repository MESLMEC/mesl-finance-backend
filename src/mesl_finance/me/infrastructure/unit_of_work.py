"""SQL transaction scope for the member's own reads."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine

from mesl_finance.me.infrastructure.repository import SqlMeRepository
from mesl_finance.shared.infrastructure.database import SqlUnitOfWork


class SqlMeUnitOfWork(SqlUnitOfWork):
    """One transaction scope carrying the caller's own read repository."""

    def __init__(self, engine: AsyncEngine, actor: str) -> None:
        super().__init__(engine, actor)
        self.me = SqlMeRepository(self)
