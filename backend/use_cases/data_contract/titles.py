import uuid

from backend.domain.entities.data_contract import DataContract
from backend.domain.interfaces.data_contract_repository import IDataContractRepository
from backend.domain.naming import slugify


class ContractTitleTaken(ValueError):
    """Another contract of the domain has the title, or one with the same slug."""


async def check_contract_title(
    repository: IDataContractRepository,
    title: str,
    domain_id: uuid.UUID,
    current: DataContract | None = None,
) -> None:
    """Refuse a title whose slug is empty or belongs to another contract of the
    domain. The slug names the contract's file in the contracts repository, so
    two contracts with one slug would overwrite each other's file. `current` is
    the contract as stored: one that keeps its file is never refused."""
    slug = slugify(title)
    if current is not None and (current.domain_id, slugify(current.title)) == (
        domain_id,
        slug,
    ):
        return
    if not slug:
        raise ValueError("Data contract title needs at least one letter or digit")
    for other in await repository.list_by_domain_id(domain_id):
        if slugify(other.title) == slug and (current is None or other.id != current.id):
            raise ContractTitleTaken(
                f"The contract '{other.title}' of this domain already uses this"
                f" title: both would be the file {slug}.yaml"
            )
