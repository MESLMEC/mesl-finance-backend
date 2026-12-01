from mesl_finance.members.application.create_member import CreateMember, CreateMemberCommand


class ProvisionMember:
    """Provision one IdP user as a finance member without opening a membership period."""

    def __init__(self, create_member: CreateMember) -> None:
        self._create_member = create_member

    async def provision(self, name: str, subject: str, actor: str) -> int:
        member = await self._create_member(
            CreateMemberCommand(name=name, iam_subject=subject), actor=actor
        )
        return member.id
