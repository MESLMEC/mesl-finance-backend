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
