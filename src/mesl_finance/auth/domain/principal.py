from dataclasses import dataclass

MEMBER_ROLE = "member"
TREASURER_ROLE = "treasurer"
FINANCE_ROLES = frozenset({MEMBER_ROLE, TREASURER_ROLE})


@dataclass(frozen=True)
class Principal:
    issuer: str
    subject: str
    roles: frozenset[str]

    @property
    def has_finance_role(self) -> bool:
        return bool(self.roles & FINANCE_ROLES)

    @property
    def is_treasurer(self) -> bool:
        return TREASURER_ROLE in self.roles


@dataclass(frozen=True)
class Caller:
    """An authenticated finance user (issue #16, stage 3).

    `member_id` is the finance member id as text: it is the database actor
    (`app.actor`) and the owner of every `/me` read.
    """

    member_id: str
    is_treasurer: bool
