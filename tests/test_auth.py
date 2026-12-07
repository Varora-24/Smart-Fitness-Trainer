"""Authentication regressions, including copied callback and transaction replay."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
import streamlit as st
import core.utils.auth as auth
import core.data.db as db


def response(user_id="user1", token="access"):
    return SimpleNamespace(
        user=SimpleNamespace(id=user_id, email=f"{user_id}@example.invalid"),
        session=SimpleNamespace(access_token=token, refresh_token="refresh"),
    )


@pytest.fixture(autouse=True)
def fake_browser(monkeypatch):
    state, query = {}, {}
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(st, "query_params", query)
    monkeypatch.setattr(auth, "_oauth_transactions", auth.OAuthTransactions())
    yield state, query


@pytest.fixture
def client():
    result = MagicMock()
    result.auth.set_session.return_value = response()
    result.auth.get_user.return_value = response()
    return result


def test_anonymous_data_access_fails_closed(client):
    with patch.object(auth, "get_supabase_client", return_value=client):
        with pytest.raises(PermissionError):
            auth.get_authenticated_client()
    client.auth.set_session.assert_not_called()


def test_actual_supabase_construction_uses_sync_storage_without_network():
    """Exercise the installed SDK constructor, rather than mocking create_client."""
    configuration = {
        "SUPABASE_URL": "https://example.invalid",
        "SUPABASE_ANON_KEY": "sb_publishable_audit_dummy_not_a_real_key",
    }
    with patch.object(auth, "get_secret", side_effect=configuration.get), \
         patch("httpx.Client.send", side_effect=AssertionError("Network is forbidden")) as send:
        actual = auth.get_supabase_client()
        assert actual.options.storage is not None
        assert actual.options.auto_refresh_token is False
        assert actual.options.persist_session is False
        assert actual.auth.get_session() is None
        # URL creation is local; it also verifies that PKCE storage is usable.
        result = actual.auth.sign_in_with_oauth({
            "provider": "google",
            "options": {"redirect_to": "https://example.invalid?login_tx=test"},
        })
        query = parse_qs(urlsplit(result.url).query)
        assert query["code_challenge_method"] == ["s256"]
        assert query["code_challenge"][0]
        assert "verifier" not in query
        send.assert_not_called()


def test_require_login_renders_forms_without_session():
    with patch.object(auth, "_render_auth_forms") as render, patch.object(st, "stop") as stop:
        auth.require_login()
    render.assert_called_once()
    stop.assert_called_once()


def test_refresh_updates_verified_identity(client):
    st.session_state.update(supabase_session=response().session, user_id="user1")
    client.auth.set_session.return_value = response(token="new-access")
    with patch.object(auth, "get_supabase_client", return_value=client):
        auth.require_login()
    assert st.session_state["supabase_session"].access_token == "new-access"
    assert st.session_state["email"] == "user1@example.invalid"


def test_owner_mismatch_rejected(client):
    st.session_state.update(supabase_session=response().session, user_id="other-user")
    with patch.object(auth, "get_supabase_client", return_value=client):
        with pytest.raises(PermissionError, match="owner"):
            auth.get_authenticated_client()


def test_invalid_refresh_clears_prior_user_results(client):
    st.session_state.update(supabase_session=response().session, user_id="user1", analysis="private")
    client.auth.set_session.side_effect = RuntimeError("expired")
    with patch.object(auth, "get_supabase_client", return_value=client), patch.object(st, "rerun"):
        auth.require_login()
    assert st.session_state == {}


@pytest.mark.parametrize("remote_error", [False, True])
def test_logout_clears_all_private_state_even_when_remote_fails(client, remote_error):
    st.session_state.update(supabase_session=response().session, user_id="user1", personal_export="private")
    if remote_error:
        client.auth.sign_out.side_effect = RuntimeError("offline")
    with patch.object(auth, "get_authenticated_client", return_value=client), patch.object(st, "rerun"):
        auth.logout()
    assert st.session_state == {}


def test_logout_stops_owned_camera_before_dropping_references(client):
    processor = SimpleNamespace(owner_id="user1", on_ended=MagicMock())
    st.session_state.update(user_id="user1", camera=processor)
    with patch.object(auth, "get_authenticated_client", return_value=client), patch.object(st, "rerun"):
        auth.logout()
    processor.on_ended.assert_called_once()
    assert st.session_state == {}


def test_data_deletion_clear_keeps_identity_but_discards_old_results():
    processor = SimpleNamespace(owner_id="user1", on_ended=MagicMock())
    st.session_state.update(user_id="user1", supabase_session="session", email="user@example.invalid",
                            camera=processor, pending_workouts={"old": "private"})
    auth._clear_session(preserve_auth=True)
    processor.on_ended.assert_called_once()
    assert set(st.session_state) == {"supabase_session", "user_id", "email"}


@pytest.mark.parametrize("query", [
    {"code": "attacker-code", "verifier": "attacker-verifier"},
    {"code": "attacker-code", "vid": "public-id"},
    {"code": "attacker-code"},
    {"code": "attacker-code", "login_tx": "unknown"},
])
def test_unbound_callback_cannot_log_browser_in(client, query):
    st.query_params.update(query)
    with patch.object(auth, "get_supabase_client", return_value=client), \
         patch.object(st, "stop"), patch.object(st, "error"):
        auth.require_login()
    assert "supabase_session" not in st.session_state
    assert st.query_params == {}
    client.auth.exchange_code_for_session.assert_not_called()


def test_callback_only_deposits_and_initiating_tab_secret_is_required(client):
    client.auth.exchange_code_for_session.return_value = response("google-user")
    tx, secret = auth._oauth_transactions.begin(client)
    st.query_params.update(code="valid-code", login_tx=tx)
    with patch.object(st, "stop"), patch.object(st, "info"):
        auth.require_login()
    assert st.session_state == {}  # unrelated callback browser never adopts it
    client.auth.exchange_code_for_session.assert_called_once_with({"auth_code": "valid-code"})
    with pytest.raises(ValueError, match="browser"):
        auth._oauth_transactions.consume(tx, "another-browser-secret")
    assert auth._oauth_transactions.consume(tx, secret).user.id == "google-user"
    with pytest.raises(ValueError):
        auth._oauth_transactions.consume(tx, secret)


def test_expired_and_reused_callbacks_are_rejected(client):
    now = [0.0]
    registry = auth.OAuthTransactions(ttl=10, clock=lambda: now[0])
    tx, secret = registry.begin(client)
    now[0] = 10
    with pytest.raises(ValueError):
        registry.complete(tx, "code")
    client.auth.exchange_code_for_session.assert_not_called()
    with pytest.raises(ValueError):
        registry.consume(tx, secret)


def test_pending_transactions_are_bounded_and_can_be_cancelled(client):
    registry = auth.OAuthTransactions(capacity=1)
    tx, secret = registry.begin(client)
    with pytest.raises(ValueError, match="Too many"):
        registry.begin(client)
    registry.cancel(tx, "wrong-secret")
    assert registry.consume(tx, secret) is None
    registry.cancel(tx, secret)
    registry.begin(client)


def test_provider_error_invalidates_transaction(client):
    registry = auth.OAuthTransactions()
    tx, secret = registry.begin(client)
    client.auth.exchange_code_for_session.side_effect = ValueError("bad code")
    with pytest.raises(ValueError):
        registry.complete(tx, "code")
    with pytest.raises(ValueError):
        registry.consume(tx, secret)


def test_callback_replay_performs_only_one_exchange(client):
    registry = auth.OAuthTransactions()
    client.auth.exchange_code_for_session.return_value = response()
    tx, secret = registry.begin(client)

    def complete():
        try:
            registry.complete(tx, "one-use-code")
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(lambda _: complete(), range(4)))
    assert outcomes.count(True) == 1
    client.auth.exchange_code_for_session.assert_called_once()
    assert registry.consume(tx, secret).user.id == "user1"


def test_profile_fields_allowlisted_and_confirmed(client):
    client.table.return_value.upsert.return_value.execute.return_value.data = [{"id": "user1"}]
    with patch.object(db, "_get_client", return_value=client):
        assert db.update_user_profile("user1", weight_kg=75.0, invalid_field="bad") is True
    payload = client.table.return_value.upsert.call_args.args[0]
    assert payload == {"id": "user1", "weight_kg": 75.0}


def test_profile_write_failure_does_not_report_success(client):
    client.table.return_value.upsert.return_value.execute.side_effect = RuntimeError("offline")
    with patch.object(db, "_get_client", return_value=client), pytest.raises(db.PersistenceError):
        db.update_user_profile("user1", weight_kg=75)
