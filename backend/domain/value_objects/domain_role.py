from enum import Enum


class DomainRole(str, Enum):
    """What a person is in one domain. Another domain gives them its own."""

    OWNER = "owner"
    STEWARD = "steward"
    MEMBER = "member"
