from datetime import date
from typing import Protocol

from mesl_finance.members.domain.adjustment import AdjustmentView, MemberAdjustment
from mesl_finance.members.domain.identity import IdentityView
from mesl_finance.members.domain.member import (
    Member,
    MembershipPeriod,
    MembershipPeriodView,
    MemberView,
)
from mesl_finance.shared.ports import UnitOfWork


class MemberRepository(Protocol):
    async def list_all(self) -> list[MemberView]:
        """Every member, in id order."""
        ...

    async def add(self, member: Member) -> MemberView:
        """Write a new member; returns the stored row."""
        ...

    async def get(self, member_id: int) -> MemberView | None:
        """One member; None when the id does not exist."""
        ...

    async def save(self, member_id: int, member: Member) -> MemberView | None:
        """Write a member's labels; None when the id does not exist."""
        ...

    async def start(self, period: MembershipPeriod) -> MembershipPeriodView | None:
        """Open one period; None when the member does not exist."""
        ...

    async def end(self, member_id: int, end_date: date) -> MembershipPeriodView | None:
        """End the open period; None when the member has none."""
        ...

    async def periods_for(self, member_id: int) -> list[MembershipPeriodView] | None:
        """One member's periods in id order; None when the member does not exist."""
        ...

    async def references_to(self, member_id: int) -> dict[str, int]:
        """Row counts in every table that references the member, by table name."""
        ...

    async def delete(self, member_id: int) -> bool:
        """Delete the member row; False when the id does not exist."""
        ...


class MemberIdentityRepository(Protocol):
    async def member_id_for(self, issuer: str, subject: str) -> int | None: ...

    async def add(self, member_id: int, issuer: str, subject: str) -> None: ...

    async def move(self, issuer: str, subject: str, member_id: int) -> IdentityView | None:
        """Re-point one identity (DELETE + INSERT); None when it does not exist."""
        ...

    async def list_for(self, member_id: int) -> list[IdentityView] | None:
        """One member's identities in issuer/subject order; None when unknown."""
        ...


class MemberUnitOfWork(UnitOfWork, Protocol):
    """The members' transaction scope: the shared scope plus its repositories."""

    @property
    def members(self) -> MemberRepository: ...

    @property
    def identities(self) -> MemberIdentityRepository: ...


class AdjustmentRepository(Protocol):
    async def add(self, adjustment: MemberAdjustment, recorded_by: str) -> AdjustmentView | None:
        """Write one adjustment; None when the member does not exist."""
        ...

    async def list_for(self, member_id: int) -> list[AdjustmentView] | None:
        """One member's adjustments in id order; None when the member does not exist."""
        ...


class AdjustmentUnitOfWork(UnitOfWork, Protocol):
    """The adjustments' transaction scope: the shared scope plus its repository."""

    @property
    def adjustments(self) -> AdjustmentRepository: ...
