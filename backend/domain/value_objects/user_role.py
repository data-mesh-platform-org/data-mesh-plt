from enum import Enum


class UserRole(str, Enum):
    """Whether a person runs the platform. What they do in a domain comes from
    their role in it (`DomainRole`)."""

    PLATFORM_ADMIN = "PLATFORM_ADMIN"
    USER = "USER"

    @classmethod
    def from_stored(cls, value: str) -> "UserRole":
        """The database still holds the roles people had before each domain kept its
        own; none of them says anything besides who is an admin."""
        return cls.PLATFORM_ADMIN if value == cls.PLATFORM_ADMIN.value else cls.USER
