import uuid

from fastapi import HTTPException

from backend.domain.entities.domain import DomainMember
from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.domain.value_objects.domain_role import DomainRole
from backend.use_cases.domain.owners import ensure_keeps_an_owner


class UpdateDomainMemberUseCase:
    def __init__(self, repository: IDomainRepository):
        self.repository = repository

    async def execute(
        self, domain_id: uuid.UUID, user_id: uuid.UUID, role: DomainRole
    ) -> DomainMember:
        async with self.repository.transaction():
            await ensure_keeps_an_owner(self.repository, domain_id, user_id, role)
            member = await self.repository.update_member_role(
                domain_id=domain_id, user_id=user_id, role=role
            )
        if not member:
            raise HTTPException(status_code=404, detail="Member not found")
        return member
