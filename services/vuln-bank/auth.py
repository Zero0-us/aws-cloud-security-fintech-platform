from flask import jsonify, request
import jwt
import datetime
import os
import sqlite3
from functools import wraps


JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-change-me-please-use-32-byte-secret")
JWT_ALGORITHM = "HS256"
JWT_TTL_SECONDS = int(os.getenv("JWT_TTL_SECONDS", "3600"))
JWT_ISSUER = os.getenv("JWT_ISSUER", "vuln-bank")
JWT_AUDIENCE = os.getenv("JWT_AUDIENCE", "vuln-bank-users")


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

        current_user = verify_token(token)
        if current_user is None:
            return jsonify({"error": "Invalid token"}), 401

        return f(current_user, *args, **kwargs)

    return decorated


def init_auth_routes(app):
    @app.route("/api/login", methods=["POST"])
    def api_login():
        auth = request.get_json()
        suspension_message = "Your account has been suspended, contact support or walk in to any of our branch to resolve the issue"

        if not auth or not auth.get("username") or not auth.get("password"):
            return jsonify({"error": "Missing credentials"}), 401

        conn = sqlite3.connect("bank.db")
        c = conn.cursor()
        c.execute(
            "SELECT * FROM users WHERE username = ? AND password = ?",
            (auth.get("username"), auth.get("password")),
        )
        user = c.fetchone()
        conn.close()

        if not user:
            return jsonify({"error": "Invalid credentials"}), 401

        if len(user) > 9 and user[9]:
            return jsonify({"error": suspension_message}), 403

        token = generate_token(user[0], user[1], user[5])

        return jsonify({
            "token": token,
            "user_id": user[0],
            "username": user[1],
            "account_number": user[3],
            "is_admin": user[5],
        })

    @app.route("/api/check_balance", methods=["GET"])
    @token_required
    def api_check_balance(current_user):
        account_number = request.args.get("account_number")

        conn = sqlite3.connect("bank.db")
        c = conn.cursor()
        c.execute("SELECT username, balance FROM users WHERE account_number = ?", (account_number,))
        user = c.fetchone()
        conn.close()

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
        data = request.get_json()

        if not data or not data.get("to_account") or not data.get("amount"):
            return jsonify({"error": "Missing transfer details"}), 400

        amount = float(data.get("amount"))
        to_account = data.get("to_account")

        conn = sqlite3.connect("bank.db")
        c = conn.cursor()
        c.execute("SELECT balance FROM users WHERE id = ?", (current_user["user_id"],))
        row = c.fetchone()
        if not row:
            conn.close()
            return jsonify({"error": "User not found"}), 404
        balance = row[0]

        if balance >= amount:
            c.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (amount, current_user["user_id"]))
            c.execute("UPDATE users SET balance = balance + ? WHERE account_number = ?", (amount, to_account))
            conn.commit()
            c.execute("SELECT username, balance FROM users WHERE account_number = ?", (to_account,))
            recipient = c.fetchone()
            conn.close()
            return jsonify({
                "status": "success",
                "new_balance": balance - amount,
                "recipient": recipient[0] if recipient else None,
                "recipient_new_balance": recipient[1] if recipient else None,
            })

        conn.close()
        return jsonify({"error": "Insufficient funds"}), 400
