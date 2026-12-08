import uuid

from backend.domain.entities.domain import Domain
from backend.domain.entities.user import User
from backend.domain.value_objects.email import Email
from backend.use_cases.data_access.principals import (
    databricks_principal,
    domain_principal,
)


def _user(**extra) -> User:
    user = User(uuid.uuid4(), "Ana", Email("ana@x.io"))
    for name, value in extra.items():
        setattr(user, name, value)
    return user


def test_a_person_is_their_email():
    assert databricks_principal(_user()) == "ana@x.io"


def test_a_person_signed_in_with_entra_id_is_their_upn():
    assert databricks_principal(_user(entra_upn="ana@bank.onmicrosoft.com")) == (
        "ana@bank.onmicrosoft.com"
    )


def test_an_empty_upn_falls_back_to_the_email():
    assert databricks_principal(_user(entra_upn="")) == "ana@x.io"


def test_a_domain_is_its_client_id_in_each_environment():
    domain = Domain(
        uuid.uuid4(), "Risco", databricks_identity={"dev": {"client_id": "app-1"}}
    )
    assert domain_principal(domain, "dev") == "app-1"
    assert domain_principal(domain, "pro") is None


def test_a_domain_without_an_identity_has_no_principal():
    assert domain_principal(Domain(uuid.uuid4(), "Risco"), "dev") is None
    broken = Domain(uuid.uuid4(), "Risco", databricks_identity={"dev": "app-1"})
    assert domain_principal(broken, "dev") is None
