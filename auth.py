"""HTTP Basic authentication, cross-site request blocking and login throttling."""

import hmac
import os
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

from flask import Response, jsonify, request

MIN_PASSWORD_LENGTH = 12
MAX_FAILURES = 10
FAILURE_WINDOW_SECONDS = 15 * 60

# Failed logins per client address. Held in memory, so each gunicorn worker counts its own.
_failures: dict[str, deque] = defaultdict(deque)


def reset_failures():
    _failures.clear()


def _is_cross_site():
    """True when a browser sent this request on behalf of another website."""
    if request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        return True
    origin = request.headers.get("Origin")
    return bool(origin) and urlsplit(origin).netloc != request.host


def _credentials_match(auth, username, password):
    if auth is None or auth.type != "basic":
        return False
    user_ok = hmac.compare_digest((auth.username or "").encode(), username.encode())
    password_ok = hmac.compare_digest((auth.password or "").encode(), password.encode())
    return user_ok and password_ok


def require_login():
    """Flask ``before_request`` hook. Denies everything unless a password is configured."""
    username = os.getenv("APP_USERNAME", "admin")
    password = os.getenv("APP_PASSWORD", "")
    if len(password) < MIN_PASSWORD_LENGTH:
        message = f"Set APP_PASSWORD ({MIN_PASSWORD_LENGTH}+ characters) to use this app."
        return jsonify({"error": message}), 503

    if _is_cross_site() and request.path.startswith("/api/"):
        return jsonify({"error": "Cross-site request blocked"}), 403

    failures = _failures[request.remote_addr or ""]
    now = time.monotonic()
    while failures and now - failures[0] > FAILURE_WINDOW_SECONDS:
        failures.popleft()
    if len(failures) >= MAX_FAILURES:
        return jsonify({"error": "Too many failed logins. Try again later."}), 429

    if _credentials_match(request.authorization, username, password):
        return None

    if request.authorization is not None:
        failures.append(now)
    return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="CRM"'})
