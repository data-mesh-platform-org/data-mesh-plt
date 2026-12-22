import uuid

from backend.domain.entities.domain import Domain
from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.use_cases.domain.names import check_domain_name


class UpdateDomainUseCase:
    def __init__(self, repository: IDomainRepository):
        self.repository = repository

    async def execute(
        self,
        domain_id: uuid.UUID,
        name: str | None = None,
        description: str | None = None,
        owner_id: uuid.UUID | None = None,
    ) -> Domain | None:
        if name is not None:
            current = await self.repository.get_by_id(domain_id)
            if current is not None and current.name != name:
                await check_domain_name(self.repository, name, domain_id)
        return await self.repository.update(
            domain_id=domain_id,
            name=name,
            description=description,
            owner_id=owner_id,
        )
