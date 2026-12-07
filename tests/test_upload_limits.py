"""Quota permits are one atomic server operation and fail closed."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import core.data.db as db


@pytest.mark.parametrize("payload,expected", [
    (True, (True, "")), (False, (False, "limit_exceeded")),
    (None, (False, "db_error")), ({"allowed": True}, (False, "db_error")),
])
def test_reserve_upload_calls_only_atomic_rpc(payload, expected):
    client = MagicMock()
    client.auth.get_user.return_value = SimpleNamespace(user=SimpleNamespace(id="owner"))
    client.rpc.return_value.execute.return_value.data = payload
    with patch.object(db, "_get_client", return_value=client):
        assert db.reserve_upload("owner") == expected
    client.rpc.assert_called_once_with("reserve_upload", {})
    client.table.assert_not_called()


def test_reservation_failure_rejects_processing():
    client = MagicMock()
    client.auth.get_user.return_value = SimpleNamespace(user=SimpleNamespace(id="owner"))
    client.rpc.return_value.execute.side_effect = RuntimeError("database offline")
    with patch.object(db, "_get_client", return_value=client):
        assert db.reserve_upload("owner") == (False, "db_error")


def test_reservation_cannot_impersonate_another_user():
    client = MagicMock()
    client.auth.get_user.return_value = SimpleNamespace(user=SimpleNamespace(id="owner"))
    with patch.object(db, "_get_client", return_value=client):
        assert db.reserve_upload("victim") == (False, "db_error")
    client.rpc.assert_not_called()


def test_client_cannot_change_server_quota():
    with pytest.raises(ValueError):
        db.reserve_upload("owner", limit=100)


def test_legacy_separate_logging_is_not_silently_accepted():
    with pytest.raises(db.PersistenceError):
        db.log_upload("owner")
