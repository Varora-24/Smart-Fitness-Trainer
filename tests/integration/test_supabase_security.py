"""Opt-in LOCAL Supabase HTTP test, including simultaneous quota reservations.

Run only after `supabase start` and `supabase db reset`:
SUPABASE_INTEGRATION=1 SUPABASE_TEST_ANON_KEY=<local anon key> pytest tests/integration -q
No production URL or privileged key is accepted. Local test users persist until reset.
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.skipif(
    os.environ.get("SUPABASE_INTEGRATION") != "1", reason="requires opt-in local Supabase"
)]


@pytest.fixture(scope="module")
def server():
    url = os.environ.get("SUPABASE_TEST_URL", "http://127.0.0.1:54321").rstrip("/")
    parts = urlsplit(url)
    if parts.hostname not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Integration tests refuse non-local Supabase URLs")
    key = os.environ.get("SUPABASE_TEST_ANON_KEY")
    if not key:
        pytest.fail("SUPABASE_TEST_ANON_KEY is required")

    def request(path, method="GET", payload=None, token=None):
        headers = {"apikey": key, "Content-Type": "application/json", "Prefer": "return=representation"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = json.dumps(payload).encode() if payload is not None else None
        req = Request(url + path, data=body, headers=headers, method=method)
        try:
            with urlopen(req, timeout=20) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except HTTPError as error:
            return error.code, json.loads(error.read())

    return request


@pytest.fixture(scope="module")
def accounts(server):
    result = []
    for _ in range(2):
        status, data = server("/auth/v1/signup", "POST", {
            "email": f"local-audit-{uuid4()}@example.com", "password": str(uuid4()) + "Aa1!"
        })
        assert status == 200, data
        assert data.get("access_token"), "Use local config with email confirmations disabled"
        result.append((data["user"]["id"], data["access_token"]))
    return result


def test_two_user_isolation_atomic_save_and_delete(server, accounts):
    owner, token_a = accounts[0]
    other, token_b = accounts[1]
    workout_id = str(uuid4())
    payload = {"p_workout_id": workout_id, "p_exercise": "curls", "p_summary": {
        "total_reps": 1, "clean_reps": 1, "bad_reps": 0, "avg_rep_score": 90
    }, "p_reps": [{"exercise": "curls", "rep_score": 90, "rep_label": "good_rep"}]}
    status, saved_id = server("/rest/v1/rpc/save_workout", "POST", payload, token_a)
    assert status == 200 and isinstance(saved_id, int), saved_id
    assert server("/rest/v1/rpc/save_workout", "POST", payload, token_a) == (200, saved_id)
    assert len(server("/rest/v1/sessions?select=*", token=token_a)[1]) == 1
    assert len(server("/rest/v1/reps?select=*", token=token_a)[1]) == 1
    assert server("/rest/v1/sessions?select=*", token=token_b) == (200, [])
    assert server("/rest/v1/reps?select=*", token=token_b) == (200, [])
    assert server(f"/rest/v1/sessions?id=eq.{saved_id}", "PATCH", {"calories": 999}, token_b) == (200, [])
    status, _ = server("/rest/v1/sessions", "POST", {"user_id": owner, "exercise": "fake"}, token_b)
    assert status == 403
    assert server("/rest/v1/rpc/delete_my_data", "POST", {}, token_b) == (200, True)
    assert len(server("/rest/v1/sessions?select=*", token=token_a)[1]) == 1
    status, export = server("/rest/v1/rpc/export_my_data", "POST", {}, token_a)
    assert status == 200 and [row["user_id"] for row in export["sessions"]] == [owner]
    assert other not in json.dumps(export)
    assert server("/rest/v1/rpc/delete_my_data", "POST", {}, token_a) == (200, True)
    assert server("/rest/v1/reps?select=*", token=token_a) == (200, [])


def test_simultaneous_reservations_grant_exactly_five(server, accounts):
    token = accounts[1][1]
    with ThreadPoolExecutor(max_workers=10) as executor:
        responses = list(executor.map(
            lambda _: server("/rest/v1/rpc/reserve_upload", "POST", {}, token), range(10)
        ))
    assert all(status == 200 for status, _ in responses), responses
    assert [data for _, data in responses].count(True) == 5
    assert [data for _, data in responses].count(False) == 5
    # Neither direct insert nor DELETE can be used to reset quota.
    assert server("/rest/v1/upload_logs", "DELETE", token=token)[0] == 403
    assert server("/rest/v1/rpc/delete_my_data", "POST", {}, token) == (200, True)
    assert server("/rest/v1/rpc/reserve_upload", "POST", {}, token) == (200, False)
