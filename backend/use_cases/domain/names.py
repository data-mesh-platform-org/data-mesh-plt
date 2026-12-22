import uuid

from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.domain.naming import slugify


class DomainNameTaken(ValueError):
    """Another domain already has the name, or one with the same slug."""


async def check_domain_name(
    repository: IDomainRepository, name: str, domain_id: uuid.UUID | None = None
) -> None:
    """Refuse a name whose slug is empty or belongs to a domain other than
    `domain_id`. The slug names the domain's repositories, schemas, contracts
    folder and Databricks principal, so 'Coração' and 'Coracao' would share them."""
    slug = slugify(name)
    if not slug:
        raise ValueError("Domain name needs at least one letter or digit")
    for other in await repository.list():
        if other.id != domain_id and slugify(other.name) == slug:
            raise DomainNameTaken(
                f"The domain '{other.name}' already uses this name: both become"
                f" '{slug}' in repositories and Databricks"
            )
