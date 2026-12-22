import pytest

from backend.use_cases.data_access.reconcile_core import (
    Changes,
    Grant,
    Securable,
    desired_grants,
    diff,
    managed_grants,
    reaches_data,
    stop_reason,
)

T1 = "dev.risco_exposicao.exposicao"
T2 = "dev.risco_exposicao.limites"
SCHEMA = Securable("schema", "dev.risco_exposicao")
CATALOG = Securable("catalog", "dev")


def _select(table, who):
    return Grant(Securable("table", table), who, "SELECT")


def _use(who, schema=SCHEMA):
    return Grant(schema, who, "USE_SCHEMA")


def test_desired_grants_select_each_table_and_use_its_schema():
    assert desired_grants([T1, T2], ["ana@x.io", "app-1"]) == {
        _select(T1, "ana@x.io"),
        _select(T2, "ana@x.io"),
        _use("ana@x.io"),
        _select(T1, "app-1"),
        _select(T2, "app-1"),
        _use("app-1"),
    }


def test_desired_grants_of_tables_in_two_schemas():
    other = "dev.cobranca_x.t"
    assert desired_grants([T1, other], ["ana@x.io"]) == {
        _select(T1, "ana@x.io"),
        _use("ana@x.io"),
        _select(other, "ana@x.io"),
        _use("ana@x.io", Securable("schema", "dev.cobranca_x")),
    }


def test_nothing_is_desired_without_principals_or_tables():
    assert desired_grants([T1], []) == set()
    assert desired_grants([], ["ana@x.io"]) == set()


def test_adding_to_an_empty_state():
    desired = desired_grants([T1], ["ana@x.io"])
    assert diff(desired, set(), {"ana@x.io"}) == Changes(
        add=frozenset(desired), remove=frozenset(), unmanaged=frozenset()
    )


def test_a_grant_already_there_is_not_added_again():
    desired = desired_grants([T1], ["ana@x.io"])
    assert diff(desired, set(desired), {"ana@x.io"}) == Changes(
        frozenset(), frozenset(), frozenset()
    )


def test_a_stale_managed_grant_is_removed():
    actual = {_select(T1, "bob@x.io"), _use("bob@x.io")}
    changes = diff(set(), actual, {"bob@x.io"})
    assert changes.remove == frozenset(actual)
    assert changes.add == frozenset()


def test_an_unmanaged_grant_is_reported_never_removed():
    manual = {_select(T1, "someone@else.io"), Grant(CATALOG, "readers", "USE_CATALOG")}
    changes = diff(set(), manual, {"ana@x.io"})
    assert changes.remove == frozenset()
    assert changes.unmanaged == frozenset(manual)


def test_only_select_on_tables_and_use_schema_on_schemas_are_managed():
    """The platform grants nothing else, so it removes nothing else."""
    others = {
        Grant(Securable("table", T1), "ana@x.io", "MODIFY"),
        Grant(SCHEMA, "ana@x.io", "SELECT"),
        Grant(Securable("table", T1), "ana@x.io", "USE_SCHEMA"),
        Grant(CATALOG, "ana@x.io", "USE_CATALOG"),
    }
    changes = diff(set(), others, {"ana@x.io"})
    assert (changes.add, changes.remove) == (frozenset(), frozenset())


def test_what_a_managed_principal_holds_beyond_the_platforms_grants_is_reported():
    """A MODIFY given by hand to a platform user is no request's doing."""
    by_hand = Grant(Securable("table", T1), "ana@x.io", "MODIFY")
    desired = desired_grants([T1], ["ana@x.io"])
    changes = diff(desired, desired | {by_hand}, {"ana@x.io"})
    assert changes == Changes(frozenset(), frozenset(), frozenset({by_hand}))


@pytest.mark.parametrize(
    "privilege", ["USE_CATALOG", "USE_SCHEMA", "CREATE_SCHEMA", "BROWSE"]
)
def test_privileges_that_reach_no_data(privilege):
    assert not reaches_data(privilege)


@pytest.mark.parametrize(
    "privilege", ["SELECT", "MODIFY", "MANAGE", "ALL_PRIVILEGES", "SOMETHING_NEW"]
)
def test_any_other_privilege_reaches_data(privilege):
    """One Databricks adds later is shown until someone says it is harmless."""
    assert reaches_data(privilege)


def test_a_dropped_table_loses_its_select_and_keeps_the_schema():
    """The port moved to a contract version without T2: T1 still needs the schema."""
    actual = desired_grants([T1, T2], ["ana@x.io"])
    changes = diff(desired_grants([T1], ["ana@x.io"]), actual, {"ana@x.io"})
    assert changes.remove == frozenset({_select(T2, "ana@x.io")})
    assert changes.add == frozenset()


def test_the_last_table_of_a_schema_dropped_loses_the_schema():
    actual = desired_grants([T1], ["ana@x.io"])
    changes = diff(set(), actual, {"ana@x.io"})
    assert changes.remove == frozenset({_select(T1, "ana@x.io"), _use("ana@x.io")})


def test_managed_grants_found():
    actual = {
        _select(T1, "ana@x.io"),
        _use("ana@x.io"),
        _select(T1, "manual"),
        Grant(SCHEMA, "ana@x.io", "MODIFY"),
    }
    assert managed_grants(actual, {"ana@x.io"}) == {
        _select(T1, "ana@x.io"),
        _use("ana@x.io"),
    }


def _removing(n: int) -> Changes:
    return Changes(
        frozenset(),
        frozenset(_select(f"dev.s.t{i}", "ana@x.io") for i in range(n)),
        frozenset(),
    )


def test_removing_exactly_the_ratio_goes_ahead():
    assert stop_reason(_removing(20), 100, 0.2, 50) is None


def test_removing_more_than_the_ratio_stops():
    assert stop_reason(_removing(21), 100, 0.2, 50) == "Would remove 21 of 100 managed grants"


def test_removing_more_than_the_count_stops():
    assert stop_reason(_removing(51), 1000, 0.2, 50) == (
        "Would remove 51 of 1000 managed grants"
    )


def test_removing_exactly_the_count_goes_ahead():
    assert stop_reason(_removing(50), 1000, 0.2, 50) is None


def test_removing_nothing_from_nothing_goes_ahead():
    assert stop_reason(_removing(0), 0, 0.2, 50) is None


def test_removing_anything_when_nothing_managed_was_found_stops():
    assert stop_reason(_removing(1), 0, 0.2, 50) == "Would remove 1 of 0 managed grants"
