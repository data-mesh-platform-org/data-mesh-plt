import uuid

from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.domain.naming import slugify, snake


class DomainNameTaken(ValueError):
    """Another domain already has the name, one with the same slug, or its schemas."""


async def check_domain_name(
    repository: IDomainRepository, name: str, domain_id: uuid.UUID | None = None
) -> None:
    """Refuse a name whose slug is empty or belongs to a domain other than
    `domain_id`. The slug names the domain's repositories, contracts folder and
    Databricks principal, so 'Coração' and 'Coracao' would share them.

    A new domain (no `domain_id`) also needs schemas no other one has: a renamed
    domain keeps those of its first name, and a deleted one has them until the
    identity workflow removes them."""
    slug = slugify(name)
    if not slug:
        raise ValueError("Domain name needs at least one letter or digit")
    domains = await repository.list()
    for other in domains:
        if other.id != domain_id and slugify(other.name) == slug:
            raise DomainNameTaken(
                f"The domain '{other.name}' already uses this name: both become"
                f" '{slug}' in repositories and Databricks"
            )
    if domain_id is not None:
        return
    schema_name = snake(name)
    for other in domains:
        if other.schema_name == schema_name:
            raise DomainNameTaken(
                f"The domain '{other.name}' was created with this name and keeps its"
                f" schemas in Databricks, such as g_{schema_name}. Choose another name"
            )
    for gone in await repository.list_removed():
        if gone.schema_name == schema_name:
            raise DomainNameTaken(
                f"The deleted domain '{gone.name}' still has its schemas in"
                f" Databricks, such as g_{schema_name}. They go in a few minutes if"
                " they are empty; until then, choose another name"
            )
