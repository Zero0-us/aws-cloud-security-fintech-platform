from flask import jsonify, request
import jwt
import datetime
import os
import time
from functools import wraps
from collections import defaultdict

from database import execute_query

JWT_SECRET = os.getenv('JWT_SECRET', 'change-this-secret-in-production')

ALGORITHMS = ['HS256']
auth_attempt_storage = defaultdict(list)
LOGIN_WINDOW_SECONDS = 15 * 60
MAX_LOGIN_ATTEMPTS = 5

def _client_ip():
    return request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()

def _allow_login_attempt(username):
    key = f"api-login:{_client_ip()}:{str(username or '').lower()}"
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
    key = f"api-login:{_client_ip()}:{str(username or '').lower()}"
    auth_attempt_storage.pop(key, None)

def generate_token(user_id, username, is_admin=False):
    payload = {
        'user_id': user_id,
        'username': username,
        'is_admin': is_admin,
        'iat': datetime.datetime.utcnow(),
        'exp': datetime.datetime.utcnow() + datetime.timedelta(hours=8)
    }
    
    token = jwt.encode(payload, JWT_SECRET, algorithm='HS256')
    return token

def verify_token(token):
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=ALGORITHMS)
        return payload
    except Exception as e:
        print(f"Token verification error: {str(e)}")
        return None


def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = None
        
        # Try to get token from Authorization header
        if 'Authorization' in request.headers:
            auth_header = request.headers['Authorization']
            try:
                # Handle 'Bearer' token format
                if 'Bearer' in auth_header:
                    token = auth_header.split(' ')[1]
                else:
                    token = auth_header
            except IndexError:
                token = None
                
        if not token and 'token' in request.cookies:
            token = request.cookies['token']
            
        if not token:
            return jsonify({'error': 'Token is missing'}), 401

        try:
            current_user = verify_token(token)
            if current_user is None:
                return jsonify({'error': 'Invalid token'}), 401
                
            return f(current_user, *args, **kwargs)
            
        except Exception as e:
            return jsonify({'error': 'Invalid token'}), 401
            
    return decorated

# New API endpoints with JWT authentication
def init_auth_routes(app):
    @app.route('/api/login', methods=['POST'])
    def api_login():
        auth = request.get_json() or {}
        suspension_message = 'Your account has been suspended, contact support or walk in to any of our branch to resolve the issue'
        
        if not auth or not auth.get('username') or not auth.get('password'):
            return jsonify({'error': 'Missing credentials'}), 401
        username = (auth.get('username') or '').strip()
        password = auth.get('password') or ''
        if not _allow_login_attempt(username):
            return jsonify({'error': 'Too many login attempts. Please try again later.'}), 429
            
        result = execute_query(
            "SELECT * FROM users WHERE username = %s AND password = %s",
            (username, password)
        )
        user = result[0] if result else None
        
        if not user:
            return jsonify({'error': 'Invalid credentials'}), 401
        _clear_login_attempts(username)

        if len(user) > 9 and user[9]:
            return jsonify({'error': suspension_message}), 403
            
        # Generate token
        token = generate_token(user[0], user[1], user[5])
        
        # Vulnerability: Exposed sensitive data in response
        return jsonify({
            'token': token,
            'user_id': user[0],
            'username': user[1],
            'account_number': user[3],
            'is_admin': user[5],
        })

    @app.route('/api/check_balance', methods=['GET'])
    @token_required
    def api_check_balance(current_user):
        # Vulnerability: No additional authorization check
        # Any valid token can check any account balance
        account_number = request.args.get('account_number')
        
        actor = execute_query(
            "SELECT account_number, is_admin FROM users WHERE id = %s",
            (current_user['user_id'],)
        )
        if not actor or (not actor[0][1] and actor[0][0] != account_number):
            return jsonify({'error': 'Access denied'}), 403

        result = execute_query(
            "SELECT username, balance FROM users WHERE account_number = %s",
            (account_number,)
        )
        user = result[0] if result else None
        
        if user:
            return jsonify({
                'username': user[0],
                'balance': user[1],
            'checked_by': current_user['username']
            })
        return jsonify({'error': 'Account not found'}), 404

    @app.route('/api/transfer', methods=['POST'])
    @token_required
    def api_transfer(current_user):
        data = request.get_json()
        
        if not data or not data.get('to_account') or not data.get('amount'):
            return jsonify({'error': 'Missing transfer details'}), 400
            
        amount = float(data.get('amount'))
        to_account = data.get('to_account')
        if amount <= 0:
            return jsonify({'error': 'Amount must be greater than zero'}), 400
        
        sender = execute_query(
            "SELECT balance FROM users WHERE id = %s",
            (current_user['user_id'],)
        )
        if not sender:
            return jsonify({'error': 'Account not found'}), 404
        balance = sender[0][0]
        
        if balance >= amount:
            execute_query(
                "UPDATE users SET balance = balance - %s WHERE id = %s",
                (amount, current_user['user_id']),
                fetch=False
            )
            execute_query(
                "UPDATE users SET balance = balance + %s WHERE account_number = %s",
                (amount, to_account),
                fetch=False
            )
            return jsonify({
                'status': 'success',
                'new_balance': balance - amount,
            })
            
        return jsonify({'error': 'Insufficient funds'}), 400
