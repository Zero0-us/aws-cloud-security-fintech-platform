import datetime
import os
import secrets
import time
from collections import defaultdict
from functools import wraps

from flask import jsonify, request
import jwt

from database import execute_query


JWT_SECRET = os.getenv("JWT_SECRET") or os.getenv("FLASK_SECRET_KEY") or secrets.token_urlsafe(32)
JWT_ALGORITHM = "HS256"
JWT_TTL_SECONDS = int(os.getenv("JWT_TTL_SECONDS", "3600"))
JWT_ISSUER = os.getenv("JWT_ISSUER", "vuln-bank")
JWT_AUDIENCE = os.getenv("JWT_AUDIENCE", "vuln-bank-users")

LOGIN_WINDOW_SECONDS = 15 * 60
MAX_LOGIN_ATTEMPTS = 5
auth_attempt_storage = defaultdict(list)


def _client_ip():
    return request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()


def _login_key(username):
    return f"api-login:{_client_ip()}:{str(username or '').lower()}"


def _allow_login_attempt(username):
    key = _login_key(username)
    now = time.time()
    auth_attempt_storage[key] = [
        timestamp for timestamp in auth_attempt_storage[key]
        if timestamp > now - LOGIN_WINDOW_SECONDS
    ]
    if len(auth_attempt_storage[key]) >= MAX_LOGIN_ATTEMPTS:
        return False
    auth_attempt_storage[key].append(now)
    return True


def _clear_login_attempts(username):
    auth_attempt_storage.pop(_login_key(username), None)


def _load_current_user(user_id):
    rows = execute_query(
        "SELECT id, username, account_number, is_admin, is_suspended FROM users WHERE id = %s",
        (user_id,),
    )
    if not rows:
        return None

    user = rows[0]
    if len(user) > 4 and user[4]:
        return None

    return {
        "user_id": user[0],
        "username": user[1],
        "account_number": user[2],
        "is_admin": bool(user[3]),
    }


def generate_token(user_id, username, is_admin=False):
    now = datetime.datetime.utcnow()
    payload = {
        "user_id": user_id,
        "username": username,
        "is_admin": bool(is_admin),
        "iat": now,
        "nbf": now,
        "exp": now + datetime.timedelta(seconds=JWT_TTL_SECONDS),
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def verify_token(token):
    try:
        return jwt.decode(
            token,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["exp", "iat", "nbf", "iss", "aud"]},
        )
    except jwt.PyJWTError:
        return None


def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = None

        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header.split(" ", 1)[1].strip()

        if not token:
            token = request.cookies.get("token")

        if not token:
            return jsonify({"error": "Token is missing"}), 401

        token_payload = verify_token(token)
        if token_payload is None:
            return jsonify({"error": "Invalid token"}), 401

        current_user = _load_current_user(token_payload.get("user_id"))
        if current_user is None:
            return jsonify({"error": "Invalid token"}), 401

        return f(current_user, *args, **kwargs)

    return decorated


def admin_required(f):
    @wraps(f)
    @token_required
    def decorated(current_user, *args, **kwargs):
        if not current_user.get("is_admin"):
            return jsonify({"error": "Not found"}), 404
        return f(current_user, *args, **kwargs)

    return decorated


def init_auth_routes(app):
    @app.route("/api/login", methods=["POST"])
    def api_login():
        auth = request.get_json() or {}
        suspension_message = "Your account has been suspended, contact support or walk in to any of our branch to resolve the issue"

        if not auth.get("username") or not auth.get("password"):
            return jsonify({"error": "Missing credentials"}), 401

        username = (auth.get("username") or "").strip()
        password = auth.get("password") or ""
        if not _allow_login_attempt(username):
            return jsonify({"error": "Too many login attempts. Please try again later."}), 429

        result = execute_query(
            "SELECT * FROM users WHERE username = %s AND password = %s",
            (username, password),
        )
        user = result[0] if result else None

        if not user:
            return jsonify({"error": "Invalid credentials"}), 401
        _clear_login_attempts(username)

        if len(user) > 9 and user[9]:
            return jsonify({"error": suspension_message}), 403

        user_context = _load_current_user(user[0])
        if user_context is None:
            return jsonify({"error": suspension_message}), 403

        token = generate_token(user_context["user_id"], user_context["username"], user_context["is_admin"])

        return jsonify({
            "token": token,
            "user_id": user_context["user_id"],
            "username": user_context["username"],
            "account_number": user_context["account_number"],
            "is_admin": user_context["is_admin"],
        })

    @app.route("/api/check_balance", methods=["GET"])
    @token_required
    def api_check_balance(current_user):
        account_number = request.args.get("account_number")

        if not current_user.get("is_admin") and current_user.get("account_number") != account_number:
            return jsonify({"error": "Access denied"}), 403

        result = execute_query(
            "SELECT username, balance FROM users WHERE account_number = %s",
            (account_number,),
        )
        user = result[0] if result else None

        if user:
            return jsonify({
                "username": user[0],
                "balance": user[1],
                "checked_by": current_user["username"],
            })
        return jsonify({"error": "Account not found"}), 404

    @app.route("/api/transfer", methods=["POST"])
    @token_required
    def api_transfer(current_user):
        data = request.get_json() or {}

        if not data.get("to_account") or not data.get("amount"):
            return jsonify({"error": "Missing transfer details"}), 400

        amount = float(data.get("amount"))
        to_account = data.get("to_account")
        if amount <= 0:
            return jsonify({"error": "Amount must be greater than zero"}), 400

        sender = execute_query(
            "SELECT balance FROM users WHERE id = %s",
            (current_user["user_id"],),
        )
        if not sender:
            return jsonify({"error": "Account not found"}), 404
        balance = sender[0][0]

        if balance < amount:
            return jsonify({"error": "Insufficient funds"}), 400

        execute_query(
            "UPDATE users SET balance = balance - %s WHERE id = %s",
            (amount, current_user["user_id"]),
            fetch=False,
        )
        execute_query(
            "UPDATE users SET balance = balance + %s WHERE account_number = %s",
            (amount, to_account),
            fetch=False,
        )
        return jsonify({
            "status": "success",
            "new_balance": balance - amount,
        })
