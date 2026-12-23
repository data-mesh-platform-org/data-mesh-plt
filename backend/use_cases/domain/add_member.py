import uuid

from fastapi import HTTPException

from backend.domain.entities.domain import DomainMember
from backend.domain.interfaces.domain_repository import (
    AlreadyMember,
    IDomainRepository,
    UnknownUser,
)
from backend.domain.value_objects.domain_role import DomainRole


class AddDomainMemberUseCase:
    def __init__(self, repository: IDomainRepository):
        self.repository = repository

    async def execute(
        self,
        domain_id: uuid.UUID,
        user_id: uuid.UUID,
        role: DomainRole = DomainRole.MEMBER,
    ) -> DomainMember:
        domain = await self.repository.get_by_id(domain_id)
        if not domain:
            raise HTTPException(status_code=404, detail="Domain not found")
        try:
            return await self.repository.add_member(
                domain_id=domain_id, user_id=user_id, role=role
            )
        except AlreadyMember:
            raise HTTPException(
                status_code=409,
                detail="This person is already a member of this domain",
            ) from None
        except UnknownUser:
            raise HTTPException(status_code=404, detail="User not found") from None
