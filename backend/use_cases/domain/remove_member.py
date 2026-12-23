import uuid

from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.use_cases.domain.owners import ensure_keeps_an_owner


class RemoveDomainMemberUseCase:
    def __init__(self, repository: IDomainRepository):
        self.repository = repository

    async def execute(self, domain_id: uuid.UUID, user_id: uuid.UUID) -> None:
        async with self.repository.transaction():
            await ensure_keeps_an_owner(self.repository, domain_id, user_id, None)
            await self.repository.remove_member(domain_id=domain_id, user_id=user_id)
