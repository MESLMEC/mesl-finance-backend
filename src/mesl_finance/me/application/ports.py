"""Application ports for the member's own reads (issue #16, stage 3)."""

from typing import Protocol

from mesl_finance.fees.domain.dues import StandingView
from mesl_finance.me.domain.me_reads import MyLoan, MyTransaction
from mesl_finance.shared.ports import UnitOfWork


class MeRepository(Protocol):
    """The caller's own rows; the member id never comes from the request body."""

    async def standing(self, member_id: int) -> StandingView:
        """The caller's `member_standing()` row, at the database's current date."""
        ...

    async def transactions(self, member_id: int) -> list[MyTransaction]:
        """Every entry linked to the caller, in id order."""
        ...

    async def loans(self, member_id: int) -> list[MyLoan]:
        """The caller's non-zero holdings, in `who_has_what`'s order."""
        ...


class MeUnitOfWork(UnitOfWork, Protocol):
    """The `/me` reads' transaction scope."""

    @property
    def me(self) -> MeRepository: ...
