"""An IdP identity (issuer, subject) as stored in `member_identities`."""

from dataclasses import dataclass


@dataclass(frozen=True)
class IdentityView:
    """One stored identity row: the member it points at plus the provider pair."""

    member_id: int
    issuer: str
    subject: str
