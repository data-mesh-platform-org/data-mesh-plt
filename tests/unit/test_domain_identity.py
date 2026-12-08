"""The state of a domain's Databricks identity."""

from datetime import UTC, datetime, timedelta

import pytest

from backend.domain.domain_identity import dev_client_id, identity_status

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
READY = {"dev": {"client_id": "0b6c1d6e-1111-4c1f-9a43-5a1c5bb0e8f2"}}


@pytest.mark.parametrize(
    ("identity", "requested_at", "expected"),
    [
        (READY, None, "ready"),
        (READY, NOW - timedelta(hours=3), "ready"),
        (None, None, "none"),
        ({}, None, "none"),
        (None, NOW, "pending"),
        (None, NOW - timedelta(minutes=59, seconds=59), "pending"),
        (None, NOW - timedelta(hours=1), "failed"),
        (None, NOW - timedelta(days=2), "failed"),
        ({"dev": {"client_id": ""}}, NOW, "pending"),
        ({"dev": {}}, NOW - timedelta(hours=2), "failed"),
    ],
)
def test_identity_status(identity, requested_at, expected):
    assert identity_status(identity, requested_at, NOW) == expected


@pytest.mark.parametrize(
    ("identity", "expected"),
    [
        (READY, READY["dev"]["client_id"]),
        (None, None),
        ({}, None),
        ({"dev": None}, None),
        ({"dev": {"client_id": ""}}, None),
        ({"pre": {"client_id": "x"}}, None),
    ],
)
def test_dev_client_id(identity, expected):
    assert dev_client_id(identity) == expected
