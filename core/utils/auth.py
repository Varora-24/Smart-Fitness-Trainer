"""Authentication with a browser-bound, one-time OAuth handoff.

Google opens a separate callback tab; only the initiating tab can adopt its
result. Transactions expire in five minutes and stay in one Python process.
Cross-process callbacks fail closed; use sticky routing or email sign-in.
"""
import hashlib
import hmac
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import streamlit as st
from supabase import Client, create_client
from supabase.lib.client_options import SyncClientOptions

logger = logging.getLogger(__name__)


@dataclass
class _LoginTransaction:
    secret_digest: bytes
    created: float
    client: Any
    exchanging: bool = False
    response: Any = None


class OAuthTransactions:
    """Bounded handoff store; callback possession cannot authenticate a browser."""

    def __init__(self, ttl: float = 300.0, capacity: int = 128, clock=time.monotonic):
        self.ttl = ttl
        self.capacity = capacity
        self.clock = clock
        self._lock = threading.Lock()
        self._pending: dict[str, _LoginTransaction] = {}

    def _expire(self) -> None:
        now = self.clock()
        for key in list(self._pending):
            if now - self._pending[key].created >= self.ttl:
                del self._pending[key]

    def begin(self, client: Any) -> tuple[str, str]:
        with self._lock:
            self._expire()
            if len(self._pending) >= self.capacity:
                raise ValueError("Too many pending sign-ins. Try again shortly.")
            transaction_id, secret = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self._pending[transaction_id] = _LoginTransaction(
                hashlib.sha256(secret.encode()).digest(), self.clock(), client
            )
            return transaction_id, secret

    def complete(self, transaction_id: str, code: str) -> None:
        """Redeem using initiating client's PKCE storage, never URL verifiers."""
        with self._lock:
            self._expire()
            transaction = self._pending.get(transaction_id)
            if transaction is None or transaction.exchanging or transaction.response is not None:
                raise ValueError("This sign-in expired, was used, or belongs to another server.")
            transaction.exchanging = True
        try:
            response = transaction.client.auth.exchange_code_for_session({"auth_code": code})
            if not response.session or not response.user:
                raise ValueError("The provider did not return a valid session.")
        except Exception:
            with self._lock:
                self._pending.pop(transaction_id, None)
            raise
        with self._lock:
            self._expire()
            if self._pending.get(transaction_id) is not transaction:
                raise ValueError("This sign-in expired. Start again in the original tab.")
            transaction.response = response

    def consume(self, transaction_id: str, secret: str) -> Any:
        with self._lock:
            self._expire()
            transaction = self._pending.get(transaction_id)
            if transaction is None:
                raise ValueError("Sign-in expired. Start again or use email.")
            if not hmac.compare_digest(
                transaction.secret_digest, hashlib.sha256(secret.encode()).digest()
            ):
                raise ValueError("Sign-in does not belong to this browser session.")
            if transaction.response is None:
                return None
            del self._pending[transaction_id]
            return transaction.response

    def cancel(self, transaction_id: str, secret: str) -> None:
        with self._lock:
            transaction = self._pending.get(transaction_id)
            if transaction and hmac.compare_digest(
                transaction.secret_digest, hashlib.sha256(secret.encode()).digest()
            ):
                del self._pending[transaction_id]


_oauth_transactions = OAuthTransactions()


def get_secret(key: str) -> str | None:
    try:
        return st.secrets[key]
    except (KeyError, FileNotFoundError):
        return os.environ.get(key)


def get_supabase_client() -> Client:
    url, key = get_secret("SUPABASE_URL"), get_secret("SUPABASE_ANON_KEY")
    if not url or not key:
        raise ValueError("Missing SUPABASE_URL or SUPABASE_ANON_KEY configuration.")
    return create_client(
        url, key,
        options=SyncClientOptions(auto_refresh_token=False, persist_session=False, flow_type="pkce"),
    )


def _adopt_response(response: Any) -> None:
    if not response.session or not response.user:
        raise ValueError("No authenticated session was returned.")
    st.session_state["supabase_session"] = response.session
    st.session_state["user_id"] = response.user.id
    st.session_state["email"] = response.user.email


def _clear_session(preserve_auth: bool = False) -> None:
    """Stop owned camera processors before discarding their final references."""
    owner_id = st.session_state.get("user_id")
    for value in list(st.session_state.values()):
        if owner_id and getattr(value, "owner_id", None) == owner_id:
            close = getattr(value, "on_ended", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    logger.warning("Camera cleanup failed during session clear", exc_info=False)
    retained = {key: st.session_state[key] for key in ("supabase_session", "user_id", "email")
                if preserve_auth and key in st.session_state}
    st.session_state.clear()
    st.session_state.update(retained)


def get_authenticated_client() -> Client:
    """Call on the script thread; anonymous persistence is never a fallback."""
    session = st.session_state.get("supabase_session")
    if session is None or not st.session_state.get("user_id"):
        raise PermissionError("Please log in before accessing workout data.")
    client = get_supabase_client()
    response = client.auth.set_session(session.access_token, session.refresh_token)
    if not response.session or not response.user:
        raise PermissionError("Your session expired. Please log in again.")
    if response.user.id != st.session_state["user_id"]:
        raise PermissionError("The authenticated session owner does not match.")
    _adopt_response(response)
    return client


def _oauth_redirect(transaction_id: str) -> str:
    url = get_secret("OAUTH_REDIRECT_URL")
    if not url:
        raise ValueError("Google sign-in needs OAUTH_REDIRECT_URL configuration.")
    parts = urlsplit(url)
    if parts.scheme != "https" and not (
        parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1"}
    ):
        raise ValueError("OAuth redirect must use HTTPS (HTTP allowed on localhost).")
    query = [(key, value) for key, value in parse_qsl(parts.query) if key != "login_tx"]
    query.append(("login_tx", transaction_id))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def _render_google_sign_in() -> None:
    if not get_secret("OAUTH_REDIRECT_URL"):
        st.caption("Google sign-in is unavailable on this deployment. Use email below.")
        return
    notice = st.session_state.pop("oauth_notice", None)
    if notice:
        st.warning(notice)
    pending = st.session_state.get("oauth_pending")
    if st.button("Prepare Google sign-in", disabled=bool(pending)):
        transaction_id = secret = None
        try:
            client = get_supabase_client()
            transaction_id, secret = _oauth_transactions.begin(client)
            response = client.auth.sign_in_with_oauth({
                "provider": "google", "options": {"redirect_to": _oauth_redirect(transaction_id)}
            })
            url = getattr(response, "url", None)
            if not url:
                raise ValueError("Could not create the Google sign-in link.")
            pending = {"id": transaction_id, "secret": secret, "url": url}
            st.session_state["oauth_pending"] = pending
        except Exception:
            if transaction_id and secret:
                _oauth_transactions.cancel(transaction_id, secret)
            logger.warning("Could not prepare Google sign-in", exc_info=False)
            st.error("Google sign-in could not start. Use email or try again.")
    if pending:
        # Streamlit link_button opens a NEW tab. Keep the initiating tab alive.
        st.link_button("Continue with Google in a new tab", pending["url"])
        st.caption("Keep this tab open. After Google sign-in, return here to finish.")

        @st.fragment(run_every=2)
        def finish_google_sign_in():
            current = st.session_state.get("oauth_pending")
            if not current:
                return
            try:
                response = _oauth_transactions.consume(current["id"], current["secret"])
            except ValueError:
                st.session_state.pop("oauth_pending", None)
                st.session_state["oauth_notice"] = "Google sign-in expired. Start again or use email."
                st.rerun(scope="app")
                return
            if response:
                st.session_state.pop("oauth_pending", None)
                _adopt_response(response)
                st.rerun(scope="app")

        finish_google_sign_in()
        if st.button("Cancel Google sign-in"):
            _oauth_transactions.cancel(pending["id"], pending["secret"])
            st.session_state.pop("oauth_pending", None)
            st.rerun()


def _render_auth_forms() -> None:
    st.markdown("### Please log in or create an account")
    _render_google_sign_in()
    client = get_supabase_client()
    login, signup = st.tabs(["Log In with Email", "Sign Up with Email"])
    with login:
        with st.form("login_form"):
            email = st.text_input("Email", key="login_email")
            password = st.text_input("Password", type="password", key="login_password")
            if st.form_submit_button("Log In"):
                if not email or not password:
                    st.error("Please enter both email and password.")
                else:
                    try:
                        _adopt_response(client.auth.sign_in_with_password(
                            {"email": email.strip(), "password": password}
                        ))
                        st.rerun()
                    except Exception:
                        logger.info("Email login failed", exc_info=False)
                        st.error("Invalid email or password.")
    with signup:
        with st.form("signup_form"):
            email = st.text_input("Email", key="signup_email")
            password = st.text_input("Password", type="password", key="signup_password")
            confirmation = st.text_input("Confirm Password", type="password", key="signup_confirm")
            if st.form_submit_button("Create Account"):
                if not email or len(password) < 8:
                    st.error("Email and a password of at least 8 characters are required.")
                elif password != confirmation:
                    st.error("Passwords do not match.")
                else:
                    try:
                        response = client.auth.sign_up({"email": email.strip(), "password": password})
                        if response.session and response.user:
                            _adopt_response(response)
                            st.rerun()
                        else:
                            st.info("Check your email to verify your account, then log in.")
                    except Exception:
                        logger.info("Email signup failed", exc_info=False)
                        st.error("Account creation could not finish. Try logging in or retry later.")


def require_login() -> None:
    query = getattr(st, "query_params", None)
    if query and any(key in query for key in ("code", "verifier", "vid", "login_tx")):
        try:
            if "verifier" in query or "vid" in query:
                raise ValueError("Legacy sign-in links are no longer accepted.")
            transaction_id, code = query.get("login_tx"), query.get("code")
            if not isinstance(transaction_id, str) or not isinstance(code, str):
                raise ValueError("Incomplete sign-in callback.")
            _oauth_transactions.complete(transaction_id, code)
            st.info("Google sign-in completed. Return to the original app tab to continue.")
        except Exception:
            logger.info("OAuth callback rejected or failed", exc_info=False)
            st.error("This sign-in link expired or could not be verified. Return to the original tab.")
        finally:
            for key in ("code", "verifier", "vid", "login_tx", "state"):
                if key in query:
                    del query[key]
        # The callback NEVER adopts a session, even in an unrelated browser.
        st.stop()
        return
    if "supabase_session" not in st.session_state:
        _render_auth_forms()
        st.stop()
        return
    try:
        get_authenticated_client()
    except Exception:
        logger.info("Authenticated session unavailable", exc_info=False)
        _clear_session()
        st.rerun()


def logout() -> None:
    pending = st.session_state.get("oauth_pending")
    if pending:
        _oauth_transactions.cancel(pending["id"], pending["secret"])
    try:
        get_authenticated_client().auth.sign_out()
    except Exception:
        logger.info("Remote sign-out unavailable; clearing local session", exc_info=False)
    finally:
        _clear_session()
    st.rerun()
