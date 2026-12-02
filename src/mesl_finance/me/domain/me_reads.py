"""The member's own read models (issue #16, stage 3). Pure Python.

`/me/standing` answers the same nine values as `GET /dues`, so it reuses
`fees.domain.dues.StandingView` rather than duplicating them. The two other
reads keep the schema's own column names (the 8.1 Q2=a rule):
`entries_current`'s kind/occurred_on/note/source plus the lines' signed sum,
and `who_has_what`'s asset_id/asset_name/quantity.
"""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class MyTransaction:
    """One entry the ledger links to the caller (``entries_current.member_id``)."""

    id: int
    kind: str
    occurred_on: date
    note: str
    source: str | None
    amount: int


@dataclass(frozen=True)
class MyLoan:
    """One asset the caller still holds (a non-zero ``who_has_what`` row)."""

    asset_id: int
    asset_name: str
    quantity: int
