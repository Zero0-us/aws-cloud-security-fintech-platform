from flask import Flask, render_template, request, redirect, url_for, jsonify, make_response, session
from datetime import datetime, timedelta
import random
import string
import html
import os
from dotenv import load_dotenv
from auth import generate_token, token_required, verify_token, init_auth_routes
import auth
from werkzeug.utils import secure_filename 
from flask_swagger_ui import get_swaggerui_blueprint
from flask_cors import CORS
from database import (
    init_connection_pool,
    init_db,
    execute_query,
    execute_transaction,
    check_database_connection,
    get_connection,
    return_connection,
)
from ai_agent_deepseek import ai_agent
from transaction_graphql import transaction_graphql_schema
from merchant_payments import init_merchant_payment_routes
import captcha_service
import email_service
import rate_limiter
import time
from functools import wraps
from collections import defaultdict
import requests
from urllib.parse import urlparse
import platform
import secrets
import hashlib
import hmac
import math
import ipaddress
import socket
from werkzeug.middleware.proxy_fix import ProxyFix

# Load environment variables
load_dotenv()

# Initialize Flask app
app = Flask(__name__)
CORS(app)

# [SN] ALB(프록시) 뒤에서 X-Forwarded-* 헤더 신뢰 (신뢰 홉: 1)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# [SN] FORCE_HTTPS: ALB 443 리스너 준비 완료 후 환경변수 FORCE_HTTPS=true 로 활성화.
# 주의: ALB HTTPS 리스너 없이 활성화하면 HTTP→HTTPS 무한 리다이렉트 발생.
FORCE_HTTPS = os.getenv('FORCE_HTTPS', 'false').lower() == 'true'

@app.before_request
def enforce_https():
    if FORCE_HTTPS and request.headers.get('X-Forwarded-Proto', 'https') == 'http':
        return redirect(request.url.replace('http://', 'https://'), 301)

@app.before_request
def _csrf_protect():
    """[CF] CSRF 방어: 쿠키 기반 요청에 Double Submit Cookie 검증"""
    if request.method not in ('POST', 'PUT', 'DELETE', 'PATCH'):
        return
    _CSRF_EXEMPT = frozenset({
        '/login', '/register',
        '/forgot-password', '/reset-password',
        '/api/login',
        '/api/v1/forgot-password', '/api/v2/forgot-password', '/api/v3/forgot-password',
        '/api/v1/reset-password', '/api/v2/reset-password', '/api/v3/reset-password',
        '/api/v3/captcha',
    })
    if request.path in _CSRF_EXEMPT:
        return
    # Authorization: Bearer 방식은 브라우저가 자동 전송 불가 → CSRF 위협 없음
    if request.headers.get('Authorization', '').startswith('Bearer '):
        return
    # 쿠키 기반 요청 → Double Submit Cookie 검증
    if request.cookies.get('token'):
        header_csrf = request.headers.get('X-CSRF-Token', '')
        cookie_csrf = request.cookies.get('csrf_token', '')
        if not header_csrf or not cookie_csrf:
            return jsonify({'status': 'error', 'message': 'CSRF token missing'}), 403
        if not hmac.compare_digest(header_csrf, cookie_csrf):
            return jsonify({'status': 'error', 'message': 'CSRF token invalid'}), 403

# [EP/IL] Server 헤더 제거 — Werkzeug 버전 등 프레임워크 정보 노출 방지
@app.after_request
def set_security_headers(response):
    response.headers.pop('Server', None)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    # [SN] 보안 응답 헤더 추가
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    # [SN] HSTS는 ALB 443 리스너가 활성화된 경우(FORCE_HTTPS=true)에만 전송
    # ALB HTTPS 없이 HSTS를 보내면 HTTP 전용 환경에서 브라우저가 영구 잠길 수 있음
    if FORCE_HTTPS:
        response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    return response

# [EP] 而ㅼ뒪? ?먮윭 ?몃뱾????湲곕낯 Werkzeug ?먮윭 ?섏씠吏 諛??ㅽ깮 ?몃젅?댁뒪 ?몄텧 諛⑹?
@app.errorhandler(404)
def not_found_error(e):
    return jsonify({'error': 'Not found'}), 404

@app.errorhandler(500)
def internal_server_error(e):
    return jsonify({'error': 'Internal server error'}), 500

# Initialize database connection pool
init_connection_pool()

# [PV] 단건 송금 상한: 서버 측 비즈니스 규칙 (클라이언트 입력 무관)
MAX_TRANSFER_AMOUNT = 10_000_000

SWAGGER_URL = '/api/docs'
API_URL = '/static/openapi.json'

swaggerui_blueprint = get_swaggerui_blueprint(
    SWAGGER_URL,
    API_URL,
    config={
        'app_name': "Vulnerable Bank API Documentation",
        'validatorUrl': None
    }
)

app.register_blueprint(swaggerui_blueprint, url_prefix=SWAGGER_URL)
init_auth_routes(app)
init_merchant_payment_routes(app)

# Hardcoded secret key (CWE-798)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-only-change-this-flask-secret")

# Rate limiting configuration
RATE_LIMIT_WINDOW = 3 * 60 * 60  # 3 hours in seconds
UNAUTHENTICATED_LIMIT = 5  # requests per IP per window
AUTHENTICATED_LIMIT = 10   # requests per user per window

# In-memory rate limiting storage
# Format: {key: [(timestamp, request_count), ...]}
rate_limit_storage = defaultdict(list)

# [PR] 비밀번호 재설정 Rate Limit 저장소 (멀티 프로세스 환경에서는 Redis 권장)
_reset_req_store = defaultdict(list)   # {ip: [timestamp, ...]}
_reset_fail_store = defaultdict(list)  # {"username:ip": [timestamp, ...]}
_RESET_REQ_LIMIT = 5        # IP당 최대 요청 수 (창 내)
_RESET_REQ_WINDOW = 15 * 60    # 15분
_RESET_FAIL_LIMIT = 5       # 계정+IP당 최대 실패 수
_RESET_FAIL_WINDOW = 30 * 60   # 30분
_RESET_TOKEN_TTL = 15 * 60     # 토큰 유효 시간 15분

def _reset_rate_check(store, key, limit, window):
    """Rate Limit 확인 (기록 없음). True=허용, False=차단."""
    now = time.time()
    store[key] = [t for t in store[key] if t > now - window]
    return len(store[key]) < limit

def _reset_rate_record(store, key):
    """이벤트 기록."""
    store[key].append(time.time())

CARD_CURRENCY_RATES = {
    'USD': {'rate': 1.0, 'symbol': '$', 'precision': 2},
    'GBP': {'rate': 0.79, 'symbol': 'GBP ', 'precision': 2},
    'NGN': {'rate': 1550.0, 'symbol': 'NGN ', 'precision': 2},
    'JPY': {'rate': 149.5, 'symbol': 'JPY ', 'precision': 2},
    'EUR': {'rate': 0.92, 'symbol': 'EUR ', 'precision': 2},
    'QAR': {'rate': 3.64, 'symbol': 'QAR ', 'precision': 2},
    'BTC': {'rate': 0.000014, 'symbol': 'BTC ', 'precision': 8},
    'ETH': {'rate': 0.0004, 'symbol': 'ETH ', 'precision': 8}
}

def normalize_card_currency(currency):
    normalized = str(currency or 'USD').upper()
    return normalized if normalized in CARD_CURRENCY_RATES else 'USD'

def convert_usd_to_card_currency(amount, currency):
    currency_code = normalize_card_currency(currency)
    rate_info = CARD_CURRENCY_RATES[currency_code]
    return round(float(amount) * rate_info['rate'], rate_info['precision'])

def cleanup_rate_limit_storage():
    """Clean up old entries from rate limit storage"""
    current_time = time.time()
    cutoff_time = current_time - RATE_LIMIT_WINDOW
    
    for key in list(rate_limit_storage.keys()):
        # Remove entries older than the rate limit window
        rate_limit_storage[key] = [
            (timestamp, count) for timestamp, count in rate_limit_storage[key]
            if timestamp > cutoff_time
        ]
        # Remove empty entries
        if not rate_limit_storage[key]:
            del rate_limit_storage[key]

def get_client_ip():
    """Get client IP address, considering proxy headers"""
    if request.headers.get('X-Forwarded-For'):
        return request.headers.get('X-Forwarded-For').split(',')[0].strip()
    elif request.headers.get('X-Real-IP'):
        return request.headers.get('X-Real-IP')
    else:
        return request.remote_addr

def check_rate_limit(key, limit):
    """Check if the request should be rate limited"""
    cleanup_rate_limit_storage()
    current_time = time.time()
    
    # Count requests in the current window
    request_count = sum(count for timestamp, count in rate_limit_storage[key] if timestamp > current_time - RATE_LIMIT_WINDOW)
    
    if request_count >= limit:
        return False, request_count, limit
    
    # Add current request
    rate_limit_storage[key].append((current_time, 1))
    return True, request_count + 1, limit



RESET_ATTEMPT_LIMIT = int(os.getenv("RESET_ATTEMPT_LIMIT", "5"))
RESET_ATTEMPT_WINDOW_SECONDS = int(os.getenv("RESET_ATTEMPT_WINDOW_SECONDS", "900"))


def generate_reset_captcha():
    left = random.randint(2, 9)
    right = random.randint(2, 9)
    session["reset_captcha_answer"] = str(left + right)
    return f"{left} + {right}"


def check_reset_attempt_limit(username):
    cleanup_rate_limit_storage()
    current_time = time.time()
    client_ip = get_client_ip()
    key = f"reset-password:{client_ip}:{username or '-'}"
    attempts = [
        (timestamp, count)
        for timestamp, count in rate_limit_storage[key]
        if timestamp > current_time - RESET_ATTEMPT_WINDOW_SECONDS
    ]
    rate_limit_storage[key] = attempts
    attempt_count = sum(count for _, count in attempts)
    if attempt_count >= RESET_ATTEMPT_LIMIT:
        return False
    rate_limit_storage[key].append((current_time, 1))
    return True


def enforce_reset_automation_controls(username, data):
    if not check_reset_attempt_limit(username):
        return jsonify({
            "status": "error",
            "message": "Too many reset attempts. Please try again later."
        }), 429

    expected = session.get("reset_captcha_answer")
    supplied = str((data or {}).get("captcha_answer", "")).strip()
    if not expected or supplied != expected:
        return jsonify({
            "status": "error",
            "message": "CAPTCHA verification failed."
        }), 400

    return None

def ai_rate_limit(f):
    """Rate limiting decorator for AI endpoints"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        client_ip = get_client_ip()
        
        # Check if this is an authenticated request
        auth_header = request.headers.get('Authorization')
        if auth_header and auth_header.startswith('Bearer '):
            # Extract token and get user info
            token = auth_header.split(' ')[1]
            try:
                user_data = verify_token(token)
                if user_data:
                    # Authenticated mode: rate limit by both user and IP
                    user_key = f"ai_auth_user_{user_data['user_id']}"
                    ip_key = f"ai_auth_ip_{client_ip}"
                    
                    # Check user-based rate limit
                    user_allowed, user_count, user_limit = check_rate_limit(user_key, AUTHENTICATED_LIMIT)
                    if not user_allowed:
                        return jsonify({
                            'status': 'error',
                            'message': f'Rate limit exceeded for user. You have made {user_count} requests in the last 3 hours. Limit is {user_limit} requests per 3 hours.',
                            'rate_limit_info': {
                                'limit_type': 'authenticated_user',
                                'current_count': user_count,
                                'limit': user_limit,
                                'window_hours': 3,
                                'user_id': user_data['user_id']
                            }
                        }), 429
                    
                    # Check IP-based rate limit
                    ip_allowed, ip_count, ip_limit = check_rate_limit(ip_key, AUTHENTICATED_LIMIT)
                    if not ip_allowed:
                        return jsonify({
                            'status': 'error',
                            'message': f'Rate limit exceeded for IP address. This IP has made {ip_count} requests in the last 3 hours. Limit is {ip_limit} requests per 3 hours.',
                            'rate_limit_info': {
                                'limit_type': 'authenticated_ip',
                                'current_count': ip_count,
                                'limit': ip_limit,
                                'window_hours': 3,
                                'client_ip': client_ip
                            }
                        }), 429
                    
                    # Both checks passed, proceed with authenticated function
                    return f(*args, **kwargs)
            except:
                pass  # Fall through to unauthenticated handling
        
        # Unauthenticated mode: rate limit by IP only
        ip_key = f"ai_unauth_ip_{client_ip}"
        ip_allowed, ip_count, ip_limit = check_rate_limit(ip_key, UNAUTHENTICATED_LIMIT)
        
        if not ip_allowed:
            return jsonify({
                'status': 'error',
                'message': f'Rate limit exceeded. This IP address has made {ip_count} requests in the last 3 hours. Limit is {ip_limit} requests per 3 hours for unauthenticated users.',
                'rate_limit_info': {
                    'limit_type': 'unauthenticated_ip',
                    'current_count': ip_count,
                    'limit': ip_limit,
                    'window_hours': 3,
                    'client_ip': client_ip,
                    'suggestion': 'Log in to get higher rate limits (10 requests per 3 hours)'
                }
            }), 429
        
        # Rate limit check passed, proceed with unauthenticated function
        return f(*args, **kwargs)
    
    return decorated_function

UPLOAD_FOLDER = 'static/uploads'
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

# [SF] SSRF 방어: 차단할 사설/예약/링크로컬 IP 대역
_BLOCKED_NETWORKS = [
    ipaddress.ip_network('127.0.0.0/8'),      # 루프백
    ipaddress.ip_network('10.0.0.0/8'),       # RFC1918 사설
    ipaddress.ip_network('172.16.0.0/12'),    # RFC1918 사설
    ipaddress.ip_network('192.168.0.0/16'),   # RFC1918 사설
    ipaddress.ip_network('169.254.0.0/16'),   # 링크로컬 / AWS IMDS
    ipaddress.ip_network('0.0.0.0/8'),        # "this" 네트워크
    ipaddress.ip_network('100.64.0.0/10'),    # Shared Address Space (RFC6598)
    ipaddress.ip_network('::1/128'),          # IPv6 루프백
    ipaddress.ip_network('fc00::/7'),         # IPv6 ULA
    ipaddress.ip_network('fe80::/10'),        # IPv6 링크로컬
]

def _is_safe_url(url: str):
    """URL의 SSRF 안전성을 검증한다. 반환: (safe: bool, reason: str|None)"""
    try:
        parsed = urlparse(url)
        # [SF] 스킴 화이트리스트: http/https 만 허용
        if parsed.scheme not in ('http', 'https'):
            return False, 'URL scheme not allowed'
        host = parsed.hostname
        if not host:
            return False, 'No host in URL'
        # [SF] DNS 해석 후 IP 검증 (DNS Rebinding 1차 방어: resolve → check)
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError:
            return False, 'Host resolution failed'
        if not infos:
            return False, 'Host resolution returned no results'
        for info in infos:
            raw_ip = info[4][0]
            try:
                ip = ipaddress.ip_address(raw_ip)
            except ValueError:
                continue
            for net in _BLOCKED_NETWORKS:
                if ip in net:
                    return False, 'URL resolves to a blocked IP range'
        return True, None
    except Exception:
        return False, 'URL validation error'

def generate_account_number():
    return ''.join(random.choices(string.digits, k=10))

def generate_card_number():
    """Generate a 16-digit card number"""
    # Vulnerability: Predictable card number generation
    return ''.join(random.choices(string.digits, k=16))

def generate_cvv():
    """Generate a 3-digit CVV"""
    # Vulnerability: Predictable CVV generation
    return ''.join(random.choices(string.digits, k=3))

@app.route('/healthz', methods=['GET'])
def health_check():
    db_healthy = check_database_connection()
    status_code = 200 if db_healthy else 503
    return jsonify({
        'status': 'ok' if db_healthy else 'error',
        'database': 'up' if db_healthy else 'down'
    }), status_code

@app.route('/graphql', methods=['GET'])
def graphql_info():
    return jsonify({
        'message': 'Send authenticated POST requests to /graphql to query transaction analytics.',
        'introspection': 'enabled',
        'examples': [
            'graphql/transaction-summary.graphql',
            'graphql/admin-transaction-overview.graphql'
        ]
    })

@app.route('/graphql', methods=['POST'])
@token_required
def graphql_endpoint(current_user):
    payload = request.get_json(silent=True) or {}
    query = payload.get('query', '')
    variables = payload.get('variables') or {}
    operation_name = payload.get('operationName')

    if not query:
        return jsonify({
            'errors': [{
                'message': 'A GraphQL query is required.'
            }]
        }), 400

    result = transaction_graphql_schema.execute(
        query,
        variable_values=variables,
        operation_name=operation_name,
        context_value={'current_user': current_user}
    )

    response = {}
    status_code = 200

    if result.errors:
        response['errors'] = []
        for error in result.errors:
            formatted_error = {'message': str(error)}
            if getattr(error, 'path', None):
                formatted_error['path'] = error.path
            response['errors'].append(formatted_error)
        status_code = 400

    if result.data is not None:
        response['data'] = result.data

    return jsonify(response), status_code

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/privacy')
def privacy():
    return render_template('privacy.html')

@app.route('/terms')
def terms():
    return render_template('terms.html')

@app.route('/compliance')
def compliance():
    return render_template('compliance.html')

@app.route('/careers')
def careers():
    return render_template('careers.html')

@app.route('/blog')
def blog():
    return render_template('blog.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        try:
            # Mass Assignment Vulnerability - Client can send additional parameters
            user_data = request.get_json()  # Changed to get_json()
            account_number = generate_account_number()
            
            # Check if username exists
            existing_user = execute_query(
                "SELECT username FROM users WHERE username = %s",
                (user_data.get('username'),)
            )
            
            if existing_user and existing_user[0]:
                return jsonify({
                    'status': 'error',
                    'message': 'Username already exists',
                    'username': user_data.get('username'),
                    'tried_at': str(datetime.now())  # Information disclosure
                }), 400
            
            # Build dynamic query based on user input fields
            # Vulnerability: Mass Assignment possible here
            fields = ['username', 'password', 'account_number']
            values = [user_data.get('username'), user_data.get('password'), account_number]
            
            # Include any additional parameters from user input
            for key, value in user_data.items():
                if key not in ['username', 'password']:
                    fields.append(key)
                    values.append(value)
            
            # Build the SQL query dynamically
            query = f"""
                INSERT INTO users ({', '.join(fields)})
                VALUES ({', '.join(['%s'] * len(fields))})
                RETURNING id, username, account_number, balance, is_admin
            """
            
            result = execute_query(query, values, fetch=True)
            
            if not result or not result[0]:
                raise Exception("Failed to create user")
                
            user = result[0]
            
            # Excessive Data Exposure in Response
            sensitive_data = {
                'status': 'success',
                'message': 'Registration successful! Proceed to login',
                'debug_data': {  # Sensitive data exposed
                    'user_id': user[0],
                    'username': user[1],
                    'account_number': user[2],
                    'balance': float(user[3]) if user[3] else 1000.0,
                    'is_admin': user[4],
                    'registration_time': str(datetime.now()),
                    'server_info': request.headers.get('User-Agent'),
                    'raw_data': user_data,  # Exposing raw input data
                    'fields_registered': fields  # Show what fields were registered
                }
            }
            
            response = jsonify(sensitive_data)
            response.headers['X-Debug-Info'] = str(sensitive_data['debug_data'])
            response.headers['X-User-Info'] = f"id={user[0]};admin={user[4]};balance={user[3]}"
            
            return response
                
        except Exception as e:
            print(f"Registration error: {str(e)}")
            return jsonify({
                'status': 'error',
                'message': 'Registration failed',
                'error': str(e)
            }), 500
        
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        try:
            data = request.get_json()
            username = data.get('username')
            password = data.get('password')
            suspension_message = 'Your account has been suspended, contact support or walk in to any of our branch to resolve the issue'
            
            print(f"Login attempt - Username: {username}")  # Debug print
            
            # SQL Injection vulnerability (intentionally vulnerable)
            query = f"SELECT * FROM users WHERE username='{username}' AND password='{password}'"
            print(f"Debug - Login query: {query}")  # Debug print
            
            user = execute_query(query)
            print(f"Debug - Query result: {user}")  # Debug print
            
            if user and len(user) > 0:
                user = user[0]  # Get first row
                print(f"Debug - Found user: {user}")  # Debug print

                if len(user) > 9 and user[9]:
                    return jsonify({
                        'status': 'error',
                        'message': suspension_message
                    }), 403
                
                # Generate JWT token instead of using session
                token = generate_token(user[0], user[1], user[5])
                print(f"Debug - Generated token: {token}")  # Debug print
                
                response = make_response(jsonify({
                    'status': 'success',
                    'message': 'Login successful',
                    'token': token,
                    'accountNumber': user[3],
                    'isAdmin':       user[5],
                    'debug_info': {  # Vulnerability: Information disclosure
                        'user_id': user[0],
                        'username': user[1],
                        'account_number': user[3],
                        'is_admin': user[5],
                        'login_time': str(datetime.now())
                    }
                }))
                # [CF/SN] HttpOnly, SameSite, Secure 속성 강제
                # Secure 플래그는 HTTPS 환경에서만 활성화 — HTTP에서 true로 고정하면 브라우저가 쿠키를 drop
                response.set_cookie('token', token, httponly=True, samesite='Lax', secure=FORCE_HTTPS,
                                    max_age=int(os.getenv('JWT_TTL_SECONDS', '3600')))
                # [CF] Double Submit Cookie: CSRF 토큰 — JS가 읽어 X-CSRF-Token 헤더로 전송
                response.set_cookie('csrf_token', secrets.token_urlsafe(32),
                                    httponly=False, samesite='Lax', secure=FORCE_HTTPS)
                return response
            
            # Vulnerability: Username enumeration
            return jsonify({
                'status': 'error',
                'message': 'Invalid credentials',
                'debug_info': {  # Vulnerability: Information disclosure
                    'attempted_username': username,
                    'time': str(datetime.now())
                }
            }), 401
            
        except Exception as e:
            print(f"Login error: {str(e)}")
            return jsonify({
                'status': 'error',
                'message': 'Login failed',
                'error': str(e)
            }), 500
        
    return render_template('login.html')

# [IL] /debug/users ?붾뱶?ъ씤???쒓굅 ???꾩껜 ?ъ슜???뺣낫(鍮꾨?踰덊샇 ?ы븿) ?몄텧 諛⑹?

@app.route('/dashboard')
@token_required
def dashboard(current_user):
    # Vulnerability: No input validation on user_id
    user = execute_query(
        "SELECT * FROM users WHERE id = %s",
        (current_user['user_id'],)
    )[0]
    
    loans = execute_query(
        "SELECT * FROM loans WHERE user_id = %s",
        (current_user['user_id'],)
    )
    
    # Create a user dictionary with all fields
    user_data = {
        'id': user[0],
        'username': user[1],
        'account_number': user[3],
        'balance': float(user[4]),
        'is_admin': user[5],
        'profile_picture': user[6] if len(user) > 6 and user[6] else 'user.png'  # Default image
    }
    
    return render_template('dashboard.html',
                         user=user_data,
                         username=user[1],
                         balance=float(user[4]),
                         account_number=user[3],
                         loans=loans,
                         is_admin=current_user.get('is_admin', False))

# Check balance endpoint
@app.route('/check_balance/<account_number>')
def check_balance(account_number):
    # Broken Object Level Authorization (BOLA) vulnerability
    # No authentication check, anyone can check any account balance
    try:
        # Vulnerability: SQL Injection possible
        user = execute_query(
            f"SELECT username, balance FROM users WHERE account_number='{account_number}'"
        )
        
        if user:
            # Vulnerability: Information disclosure
            return jsonify({
                'status': 'success',
                'username': user[0][0],
                'balance': float(user[0][1]),
                'account_number': account_number
            })
        return jsonify({
            'status': 'error',
            'message': 'Account not found'
        }), 404
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

# Transfer endpoint
@app.route('/transfer', methods=['POST'])
@token_required
def transfer(current_user):
    try:
        data = request.get_json()

        # [CF] 중요 거래 재인증: 송금 전 비밀번호 확인
        confirm_password = (data or {}).get('confirm_password', '')
        if not confirm_password:
            return jsonify({'status': 'error', 'message': 'Password confirmation required'}), 400
        reauth = execute_query(
            "SELECT id FROM users WHERE id = %s AND password = %s",
            (current_user['user_id'], confirm_password)
        )
        if not reauth:
            return jsonify({'status': 'error', 'message': 'Password confirmation failed'}), 403

        # [PV] 타입 검증: amount 가 숫자로 변환 가능한지 확인
        raw_amount = data.get('amount')
        try:
            amount = float(raw_amount)
        except (TypeError, ValueError):
            app.logger.warning(
                f"[PV] 비정상 송금 시도 (타입 오류): user_id={current_user['user_id']}, amount={raw_amount!r}"
            )
            return jsonify({'status': 'error', 'message': 'Invalid transfer request'}), 400

        # [PV] 유한수 검증 (NaN, Infinity 거부)
        if not math.isfinite(amount):
            app.logger.warning(
                f"[PV] 비정상 송금 시도 (비유한수): user_id={current_user['user_id']}, amount={amount}"
            )
            return jsonify({'status': 'error', 'message': 'Invalid transfer request'}), 400

        # [PV] 양수 강제 (0 이하, 음수 모두 거부)
        if amount <= 0:
            app.logger.warning(
                f"[PV] 비정상 송금 시도 (0 이하): user_id={current_user['user_id']}, amount={amount}"
            )
            return jsonify({'status': 'error', 'message': 'Invalid transfer request'}), 400

        # [PV] 상한 검증: 단건 한도 초과 차단
        if amount > MAX_TRANSFER_AMOUNT:
            app.logger.warning(
                f"[PV] 비정상 송금 시도 (상한 초과): user_id={current_user['user_id']}, amount={amount}"
            )
            return jsonify({'status': 'error', 'message': 'Transfer amount exceeds the maximum limit'}), 400

        to_account = data.get('to_account')

        # [PV] 동시성 방어: SELECT FOR UPDATE로 송신자 행을 잠근 뒤
        # 조건부 UPDATE(balance >= amount)로 차감 — 이중 출금(race condition) 방지
        conn = None
        try:
            conn = get_connection()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT account_number, balance FROM users WHERE id = %s FOR UPDATE",
                    (current_user['user_id'],)
                )
                sender_row = cur.fetchone()
                from_account = sender_row[0]
                balance = float(sender_row[1])

                if from_account == to_account:
                    conn.rollback()
                    return jsonify({'status': 'error', 'message': 'Invalid transfer request'}), 400

                cur.execute(
                    "SELECT id FROM users WHERE account_number = %s",
                    (to_account,)
                )
                if not cur.fetchone():
                    conn.rollback()
                    return jsonify({'status': 'error', 'message': 'Recipient account not found'}), 400

                # 조건부 차감: 잔액 부족이면 rowcount=0 → 롤백 (동시 요청에도 안전)
                cur.execute(
                    "UPDATE users SET balance = balance - %s WHERE id = %s AND balance >= %s",
                    (amount, current_user['user_id'], amount)
                )
                if cur.rowcount == 0:
                    conn.rollback()
                    app.logger.warning(
                        f"[PV] 잔액 부족 송금 차단: user_id={current_user['user_id']}, "
                        f"balance={balance}, amount={amount}"
                    )
                    return jsonify({'status': 'error', 'message': 'Insufficient funds'}), 400

                # [PV] 거래 후 불변 조건: 차감 결과 잔액이 0 이상인지 DB에서 재확인
                cur.execute(
                    "SELECT balance FROM users WHERE id = %s",
                    (current_user['user_id'],)
                )
                post_balance = float(cur.fetchone()[0])
                if post_balance < 0:
                    conn.rollback()
                    app.logger.error(
                        f"[PV] 불변 조건 위반 — 잔액 음수 감지: user_id={current_user['user_id']}, "
                        f"post_balance={post_balance}"
                    )
                    return jsonify({'status': 'error', 'message': 'Transaction integrity check failed'}), 500

                cur.execute(
                    "UPDATE users SET balance = balance + %s WHERE account_number = %s",
                    (amount, to_account)
                )
                cur.execute(
                    """INSERT INTO transactions
                       (from_account, to_account, amount, transaction_type, description)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (from_account, to_account, amount, 'transfer',
                     data.get('description', 'Transfer'))
                )
                conn.commit()

            return jsonify({
                'status': 'success',
                'message': 'Transfer Completed',
                'new_balance': post_balance
            })

        except Exception as e:
            if conn:
                conn.rollback()
            return jsonify({'status': 'error', 'message': str(e)}), 500
        finally:
            if conn:
                return_connection(conn)
            
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

# Get transaction history endpoint
@app.route('/transactions/<account_number>')
def get_transaction_history(account_number):
    # Vulnerability: No authentication required (BOLA)
    # Vulnerability: SQL Injection possible
    try:
        query = f"""
            SELECT 
                id,
                from_account,
                to_account,
                amount,
                timestamp,
                transaction_type,
                description
            FROM transactions 
            WHERE from_account='{account_number}' OR to_account='{account_number}'
            ORDER BY timestamp DESC
        """
        
        transactions = execute_query(query)
        
        # Vulnerability: Information disclosure
        transaction_list = [{
            'id': t[0],
            'from_account': t[1],
            'to_account': t[2],
            'amount': float(t[3]),
            'timestamp': str(t[4]),
            'type': t[5],
            'description': t[6]
            #'query_used': query  # Vulnerability: Exposing SQL query
        } for t in transactions]
        
        return jsonify({
            'status': 'success',
            'account_number': account_number,
            'transactions': transaction_list,
            'server_time': str(datetime.now())  # Vulnerability: Server information disclosure
        })
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e),
            'query': query,  # Vulnerability: Query exposure
            'account_number': account_number
        }), 500

@app.route('/upload_profile_picture', methods=['POST'])
@token_required
def upload_profile_picture(current_user):
    if 'profile_picture' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
        
    file = request.files['profile_picture']
    
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
        
    try:
        # Vulnerability: No file type validation
        # Vulnerability: Using user-controlled filename
        # Vulnerability: No file size check
        # Vulnerability: No content-type validation
        filename = secure_filename(file.filename)
        
        # Add random prefix to prevent filename collisions
        filename = f"{random.randint(1, 1000000)}_{filename}"
        
        # Vulnerability: Path traversal possible if filename contains ../
        file_path = os.path.join(UPLOAD_FOLDER, filename)
        
        file.save(file_path)
        
        # Update database with just the filename
        execute_query(
            "UPDATE users SET profile_picture = %s WHERE id = %s",
            (filename, current_user['user_id']),
            fetch=False
        )
        
        return jsonify({
            'status': 'success',
            'message': 'Profile picture uploaded successfully',
            'file_path': os.path.join('static/uploads', filename)  # Vulnerability: Path disclosure
        })
        
    except Exception as e:
        # Vulnerability: Detailed error exposure
        print(f"Profile picture upload error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': str(e),
            'file_path': file_path  # Vulnerability: Information disclosure
        }), 500

# Upload profile picture by URL
@app.route('/upload_profile_picture_url', methods=['POST'])
@token_required
def upload_profile_picture_url(current_user):
    try:
        data = request.get_json() or {}
        image_url = data.get('image_url')

        if not image_url:
            return jsonify({'status': 'error', 'message': 'image_url is required'}), 400

        # [SF] URL 검증: 스킴 화이트리스트 + DNS 해석 후 IP 대역 차단
        safe, reason = _is_safe_url(image_url)
        if not safe:
            app.logger.warning(
                f"[SF] SSRF 시도 차단: user_id={current_user['user_id']}, reason={reason}"
            )
            return jsonify({'status': 'error', 'message': 'Invalid or disallowed URL'}), 400

        # [SF] 리다이렉트 비활성화, SSL 검증, 타임아웃, 응답 크기 상한 5MB
        _MAX_RESP_BYTES = 5 * 1024 * 1024
        try:
            resp = requests.get(
                image_url,
                timeout=10,
                allow_redirects=False,  # [SF] 리다이렉트 비활성화 (리다이렉트 기반 우회 차단)
                verify=True,            # [SF] SSL 인증서 검증 활성화
                stream=True
            )
        except requests.exceptions.RequestException:
            return jsonify({'status': 'error', 'message': 'Failed to fetch URL'}), 400

        # 2xx 만 허용 (3xx 리다이렉트, 4xx/5xx 오류 모두 거부)
        if not (200 <= resp.status_code < 300):
            return jsonify({'status': 'error', 'message': 'Failed to fetch URL'}), 400

        # [SF] 응답 크기 제한
        content = b''
        for chunk in resp.iter_content(65536):
            content += chunk
            if len(content) > _MAX_RESP_BYTES:
                return jsonify({'status': 'error', 'message': 'Image file too large'}), 400

        # Derive filename from URL path
        parsed = urlparse(image_url)
        basename = os.path.basename(parsed.path) or 'downloaded'
        filename = secure_filename(basename)
        filename = f"{random.randint(1, 1000000)}_{filename}"
        file_path = os.path.join(UPLOAD_FOLDER, filename)

        with open(file_path, 'wb') as f:
            f.write(content)

        execute_query(
            "UPDATE users SET profile_picture = %s WHERE id = %s",
            (filename, current_user['user_id']),
            fetch=False
        )

        return jsonify({
            'status': 'success',
            'message': 'Profile picture imported from URL',
            'file_path': os.path.join('static/uploads', filename)
        })
    except Exception as e:
        app.logger.error(f"URL image import error: {e}")
        return jsonify({
            'status': 'error',
            'message': 'Failed to process image URL'
        }), 500

# Update user bio (Stored XSS vulnerability - no input sanitization)
@app.route('/update_bio', methods=['POST'])
@token_required
def update_bio(current_user):
    try:
        data = request.get_json() or {}
        bio = data.get('bio', '')

        # Store bio without ANY sanitization - Stored XSS vulnerability
        execute_query(
            "UPDATE users SET bio = %s WHERE id = %s",
            (bio, current_user['user_id']),
            fetch=False
        )

        return jsonify({
            'status': 'success',
            'message': 'Bio updated successfully',
            'bio': bio  # Echo back the unsanitized input
        })
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

# INTERNAL-ONLY ENDPOINTS FOR SSRF DEMO (INTENTIONALLY SENSITIVE)
def _is_loopback_request():
    try:
        ip = request.remote_addr or ''
        return ip == '127.0.0.1' or ip.startswith('127.') or ip == '::1'
    except Exception:
        return False

@app.route('/internal/secret', methods=['GET'])
def internal_secret():
    # Soft internal check: allow only loopback requests
    if not _is_loopback_request():
        return jsonify({'error': 'Internal resource. Loopback only.'}), 403

    demo_env = {k: os.getenv(k) for k in [
        'DB_NAME','DB_USER','DB_PASSWORD','DB_HOST','DB_PORT','DEEPSEEK_API_KEY'
    ]}
    # Preview sensitive values (intentionally exposing)
    if demo_env.get('DEEPSEEK_API_KEY'):
        demo_env['DEEPSEEK_API_KEY'] = demo_env['DEEPSEEK_API_KEY'][:8] + '...'

    return jsonify({
        'status': 'internal',
        'note': 'Intentionally sensitive data for SSRF demonstration',
        'secrets': {
            'app_secret_key': app.secret_key,
            'jwt_secret': getattr(auth, 'JWT_SECRET', None),
            'env_preview': demo_env
        },
        'system': {
            'platform': platform.platform(),
            'python_version': platform.python_version()
        }
    })

@app.route('/internal/config.json', methods=['GET'])
def internal_config():
    if not _is_loopback_request():
        return jsonify({'error': 'Internal resource. Loopback only.'}), 403

    cfg = {
        'app': {
            'name': 'Vulnerable Bank',
            'debug': True,
            'swagger_url': SWAGGER_URL,
        },
        'rate_limits': {
            'window_seconds': RATE_LIMIT_WINDOW,
            'unauthenticated_limit': UNAUTHENTICATED_LIMIT,
            'authenticated_limit': AUTHENTICATED_LIMIT
        }
    }
    return jsonify(cfg)

# Cloud metadata mock (e.g., AWS IMDS) for SSRF demos
@app.route('/latest/meta-data/', methods=['GET'])
def metadata_root():
    if not _is_loopback_request():
        return make_response('Forbidden', 403)
    body = '\n'.join([
        'ami-id',
        'hostname',
        'iam/',
        'instance-id',
        'local-ipv4',
        'public-ipv4',
        'security-groups'
    ]) + '\n'
    resp = make_response(body, 200)
    resp.mimetype = 'text/plain'
    return resp

@app.route('/latest/meta-data/ami-id', methods=['GET'])
def metadata_ami():
    if not _is_loopback_request():
        return make_response('Forbidden', 403)
    return make_response('ami-0demo1234567890\n', 200)

@app.route('/latest/meta-data/hostname', methods=['GET'])
def metadata_hostname():
    if not _is_loopback_request():
        return make_response('Forbidden', 403)
    return make_response('vulnbank.internal\n', 200)

@app.route('/latest/meta-data/instance-id', methods=['GET'])
def metadata_instance():
    if not _is_loopback_request():
        return make_response('Forbidden', 403)
    return make_response('i-0demo1234567890\n', 200)

@app.route('/latest/meta-data/local-ipv4', methods=['GET'])
def metadata_local_ip():
    if not _is_loopback_request():
        return make_response('Forbidden', 403)
    return make_response('127.0.0.1\n', 200)

@app.route('/latest/meta-data/public-ipv4', methods=['GET'])
def metadata_public_ip():
    if not _is_loopback_request():
        return make_response('Forbidden', 403)
    return make_response('198.51.100.42\n', 200)

@app.route('/latest/meta-data/security-groups', methods=['GET'])
def metadata_sg():
    if not _is_loopback_request():
        return make_response('Forbidden', 403)
    return make_response('default\n', 200)

@app.route('/latest/meta-data/iam/', methods=['GET'])
def metadata_iam_root():
    if not _is_loopback_request():
        return make_response('Forbidden', 403)
    return make_response('security-credentials/\n', 200)

@app.route('/latest/meta-data/iam/security-credentials/', methods=['GET'])
def metadata_iam_list():
    if not _is_loopback_request():
        return make_response('Forbidden', 403)
    return make_response('vulnbank-role\n', 200)

@app.route('/latest/meta-data/iam/security-credentials/vulnbank-role', methods=['GET'])
def metadata_iam_role():
    if not _is_loopback_request():
        return jsonify({'error': 'Forbidden'}), 403
    creds = {
        'Code': 'Success',
        'LastUpdated': datetime.now().isoformat(),
        'Type': 'AWS-HMAC',
        'AccessKeyId': 'ASIADEMO1234567890',
        'SecretAccessKey': 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYDEMODEMO',
        'Token': 'IQoJb3JpZ2luX2VjEJ//////////wEaCXVzLXdlc3QtMiJIMEYCIQCdemo',
        'Expiration': (datetime.now() + timedelta(hours=1)).isoformat(),
        'RoleArn': 'arn:aws:iam::123456789012:role/vulnbank-role'
    }
    return jsonify(creds)

# Loan request endpoint
@app.route('/request_loan', methods=['POST'])
@token_required
def request_loan(current_user):
    try:
        data = request.get_json()
        # Vulnerability: No input validation on amount
        amount = float(data.get('amount'))
        
        execute_query(
            "INSERT INTO loans (user_id, amount) VALUES (%s, %s)",
            (current_user['user_id'], amount),
            fetch=False
        )
        
        return jsonify({
            'status': 'success',
            'message': 'Loan requested successfully'
        })
        
    except Exception as e:
        print(f"Loan request error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

# Admin endpoint: authenticated admins only; legacy hidden URL removed.
@app.route('/admin')
@token_required
def admin_panel(current_user):
    if not current_user.get('is_admin'):
        return jsonify({'error': 'Not found'}), 404

    # Basic pagination to avoid rendering every user at once
    page = max(request.args.get('page', default=1, type=int), 1)
    per_page = 10

    total_users = execute_query("SELECT COUNT(*) FROM users")[0][0]
    total_pages = max((total_users + per_page - 1) // per_page, 1)
    page = min(page, total_pages)
    offset = (page - 1) * per_page

    users = execute_query(
        "SELECT * FROM users ORDER BY id LIMIT %s OFFSET %s",
        (per_page, offset)
    )

    loan_page = max(request.args.get('loan_page', default=1, type=int), 1)
    loan_per_page = 10
    total_pending_loans = execute_query("SELECT COUNT(*) FROM loans WHERE status='pending'")[0][0]
    loan_total_pages = max((total_pending_loans + loan_per_page - 1) // loan_per_page, 1)
    loan_page = min(loan_page, loan_total_pages)
    loan_offset = (loan_page - 1) * loan_per_page

    pending_loans = execute_query(
        "SELECT * FROM loans WHERE status='pending' ORDER BY id LIMIT %s OFFSET %s",
        (loan_per_page, loan_offset)
    )
    
    return render_template(
        'admin.html',
        users=users,
        pending_loans=pending_loans,
        page=page,
        total_pages=total_pages,
        total_users=total_users,
        per_page=per_page,
        loan_page=loan_page,
        loan_total_pages=loan_total_pages,
        total_pending_loans=total_pending_loans,
        loan_per_page=loan_per_page
    )

@app.route('/admin/approve_loan/<int:loan_id>', methods=['POST'])
@token_required
def approve_loan(current_user, loan_id):
    if not current_user.get('is_admin'):
        return jsonify({'error': 'Access Denied'}), 403
    
    try:
        # Vulnerability: Race condition in loan approval
        # Vulnerability: No validation if loan is already approved
        loan = execute_query(
            "SELECT * FROM loans WHERE id = %s",
            (loan_id,)
        )[0]
        
        if loan:
            # Vulnerability: No transaction atomicity
            # Vulnerability: No validation of loan amount
            queries = [
                (
                    "UPDATE loans SET status='approved' WHERE id = %s",
                    (loan_id,)
                ),
                (
                    "UPDATE users SET balance = balance + %s WHERE id = %s",
                    (float(loan[2]), loan[1])
                )
            ]
            execute_transaction(queries)
            
            return jsonify({
                'status': 'success',
                'message': 'Loan approved successfully',
                'debug_info': {  # Vulnerability: Information disclosure
                    'loan_id': loan_id,
                    'loan_amount': float(loan[2]),
                    'user_id': loan[1],
                    'approved_by': current_user['username'],
                    'approved_at': str(datetime.now()),
                    'loan_details': {  # Excessive data exposure
                        'id': loan[0],
                        'user_id': loan[1],
                        'amount': float(loan[2]),
                        'status': loan[3]
                    }
                }
            })
        
        return jsonify({
            'status': 'error',
            'message': 'Loan not found',
            'loan_id': loan_id
        }), 404
        
    except Exception as e:
        # Vulnerability: Detailed error exposure
        print(f"Loan approval error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': 'Failed to approve loan',
            'error': str(e),
            'loan_id': loan_id
        }), 500

# Delete account endpoint
@app.route('/admin/delete_account/<int:user_id>', methods=['POST'])
@token_required
def delete_account(current_user, user_id):
    if not current_user.get('is_admin'):
        return jsonify({'error': 'Access Denied'}), 403
    
    try:
        # Vulnerability: No user confirmation required
        # Vulnerability: No audit logging
        # Vulnerability: No backup creation
        execute_query(
            "DELETE FROM users WHERE id = %s",
            (user_id,),
            fetch=False
        )
        
        return jsonify({
            'status': 'success',
            'message': 'Account deleted successfully',
            'debug_info': {
                'deleted_user_id': user_id,
                'deleted_by': current_user['username'],
                'timestamp': str(datetime.now())
            }
        })
        
    except Exception as e:
        print(f"Delete account error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/admin/toggle_suspension/<int:user_id>', methods=['POST'])
@token_required
def toggle_account_suspension(current_user, user_id):
    if not current_user.get('is_admin'):
        return jsonify({'error': 'Access Denied'}), 403

    try:
        if user_id == current_user.get('user_id'):
            return jsonify({
                'status': 'error',
                'message': 'You cannot suspend your own account'
            }), 400

        user = execute_query(
            "SELECT id, username, is_suspended, is_admin FROM users WHERE id = %s",
            (user_id,)
        )

        if not user:
            return jsonify({
                'status': 'error',
                'message': 'User not found'
            }), 404

        user = user[0]
        new_status = not bool(user[2])

        execute_query(
            "UPDATE users SET is_suspended = %s WHERE id = %s",
            (new_status, user_id),
            fetch=False
        )

        return jsonify({
            'status': 'success',
            'message': f"Account {'suspended' if new_status else 'unsuspended'} successfully",
            'user': {
                'id': user_id,
                'username': user[1],
                'is_suspended': new_status,
                'role': 'Admin' if user[3] else 'User'
            }
        })

    except Exception as e:
        print(f"Toggle suspension error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

# Create admin endpoint
@app.route('/admin/create_admin', methods=['POST'])
@token_required
def create_admin(current_user):
    if not current_user.get('is_admin'):
        return jsonify({'error': 'Access Denied'}), 403
    
    try:
        data = request.get_json()
        username = data.get('username')
        password = data.get('password')
        account_number = generate_account_number()
        
        # Vulnerability: SQL injection possible
        # Vulnerability: No password complexity requirements
        # Vulnerability: No account number uniqueness check
        execute_query(
            f"INSERT INTO users (username, password, account_number, is_admin) VALUES ('{username}', '{password}', '{account_number}', true)",
            fetch=False
        )
        
        return jsonify({
            'status': 'success',
            'message': 'Admin created successfully'
        })
        
    except Exception as e:
        print(f"Create admin error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500


# Forgot password endpoint
@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        try:
            data = request.get_json()  # Changed to get_json()
            username = data.get('username')
            
            # Vulnerability: SQL Injection possible
            user = execute_query(
                f"SELECT id FROM users WHERE username='{username}'"
            )
            
            if user:
                # Weak reset pin logic (CWE-330)
                # Using only 3 digits makes it easily guessable
                reset_pin = str(random.randint(100, 999))
                
                # Store the reset PIN in database (in plaintext - CWE-319)
                execute_query(
                    "UPDATE users SET reset_pin = %s WHERE username = %s",
                    (reset_pin, username),
                    fetch=False
                )
                
                # Vulnerability: Information disclosure
                return jsonify({
                    'status': 'success',
                    'message': 'Reset PIN has been sent to your email.',
                    'debug_info': {  # Vulnerability: Information disclosure
                        'timestamp': str(datetime.now()),
                        'username': username,
                        'pin_length': len(reset_pin),
                        'pin': reset_pin  # Intentionally exposing pin for learning
                    }
                })
            else:
                # Vulnerability: Username enumeration
                return jsonify({
                    'status': 'error',
                    'message': 'User not found'
                }), 404
                
        except Exception as e:
            print(f"Forgot password error: {str(e)}")
            return jsonify({
                'status': 'error',
                'message': str(e)
            }), 500
            
    return render_template('forgot_password.html')

# Reset password endpoint
@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    if request.method == 'POST':
        try:
            data = request.get_json()
            username = data.get('username')
            reset_pin = data.get('reset_pin')
            new_password = data.get('new_password')
            guard_response = enforce_reset_automation_controls(username, data)
            if guard_response:
                return guard_response
            
            # [AU] PIN reset attempts are rate-limited and CAPTCHA-protected.
            # Vulnerability: Timing attack possible in PIN verification
            user = execute_query(
                "SELECT id FROM users WHERE username = %s AND reset_pin = %s",
                (username, reset_pin)
            )
            
            if user:
                # Vulnerability: No password complexity requirements
                # Vulnerability: No password history check
                execute_query(
                    "UPDATE users SET password = %s, reset_pin = NULL WHERE username = %s",
                    (new_password, username),
                    fetch=False
                )
                
                return jsonify({
                    'status': 'success',
                    'message': 'Password has been reset successfully'
                })
            else:
                # Vulnerability: Username enumeration possible
                return jsonify({
                    'status': 'error',
                    'message': 'Invalid reset PIN'
                }), 400
                
        except Exception as e:
            # Vulnerability: Detailed error exposure
            print(f"Reset password error: {str(e)}")
            return jsonify({
                'status': 'error',
                'message': 'Password reset failed',
                'error': str(e)
            }), 500
            
    return render_template('reset_password.html', captcha_question=generate_reset_captcha())

# V1 API - Maintains all current vulnerabilities
@app.route('/api/v1/forgot-password', methods=['POST'])
def api_v1_forgot_password():
    try:
        data = request.get_json()
        username = data.get('username')
        
        # Vulnerability: SQL Injection possible
        user = execute_query(
            f"SELECT id FROM users WHERE username='{username}'"
        )
        
        if user:
            # Weak reset pin logic (CWE-330)
            # Using only 3 digits makes it easily guessable
            reset_pin = str(random.randint(100, 999))
            
            # Store the reset PIN in database (in plaintext - CWE-319)
            execute_query(
                "UPDATE users SET reset_pin = %s WHERE username = %s",
                (reset_pin, username),
                fetch=False
            )
            
            # Vulnerability: Information disclosure
            return jsonify({
                'status': 'success',
                'message': 'Reset PIN has been sent to your email.',
                'debug_info': {  # Vulnerability: Information disclosure
                    'timestamp': str(datetime.now()),
                    'username': username,
                    'pin_length': len(reset_pin),
                    'pin': reset_pin  # Intentionally exposing pin for learning
                }
            })
        else:
            # Vulnerability: Username enumeration
            return jsonify({
                'status': 'error',
                'message': 'User not found'
            }), 404
                
    except Exception as e:
        # Vulnerability: Detailed error exposure
        print(f"Forgot password error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

# V2 API - Fixes excessive data exposure but still vulnerable to other issues
@app.route('/api/v2/forgot-password', methods=['POST'])
def api_v2_forgot_password():
    try:
        data = request.get_json()
        username = data.get('username')
        
        # Vulnerability: SQL Injection still possible
        user = execute_query(
            f"SELECT id FROM users WHERE username='{username}'"
        )
        
        if user:
            # Weak reset pin logic (CWE-330) - still using 3 digits
            reset_pin = str(random.randint(100, 999))
            
            # Store the reset PIN in database (in plaintext - CWE-319)
            execute_query(
                "UPDATE users SET reset_pin = %s WHERE username = %s",
                (reset_pin, username),
                fetch=False
            )
            
            # Fixed: No longer exposing PIN and PIN length in response
            return jsonify({
                'status': 'success',
                'message': 'Reset PIN has been sent to your email.',
                'debug_info': {  # Still excessive data exposure but not PIN
                    'timestamp': str(datetime.now()),
                    'username': username
                    # PIN and PIN length removed
                }
            })
        else:
            # Vulnerability: Username enumeration still possible
            return jsonify({
                'status': 'error',
                'message': 'User not found'
            }), 404
                
    except Exception as e:
        # Vulnerability: Detailed error exposure still exists
        print(f"Forgot password error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

# [PR] CAPTCHA 챌린지 발급 엔드포인트
@app.route('/api/v3/captcha', methods=['GET'])
def api_v3_captcha():
    return jsonify(captcha_service.generate())


# V3 API - [PR] 암호학적 토큰 기반 재설정, Rate Limit, 사용자 열거 방지
@app.route('/api/v3/forgot-password', methods=['POST'])
def api_v3_forgot_password():
    try:
        data = request.get_json() or {}
        username        = data.get('username', '')
        captcha_token   = data.get('captcha_token', '')
        captcha_answer  = data.get('captcha_answer', '')

        # [PR] CAPTCHA 서버 측 검증 — 실패 시 즉시 거부 (rate limit 소모 전)
        if not captcha_service.verify(captcha_token, captcha_answer):
            return jsonify({'status': 'error', 'message': 'CAPTCHA 검증 실패'}), 400

        # [PR] IP 기준 Rate Limit (Redis → in-memory fallback)
        client_ip = get_client_ip()
        rl_key = f"rr:{client_ip}"
        if not rate_limiter.check(rl_key, _RESET_REQ_LIMIT, _RESET_REQ_WINDOW):
            return jsonify({'status': 'success',
                            'message': '해당 계정이 있으면 재설정 안내를 보냈습니다'}), 200
        rate_limiter.record(rl_key, _RESET_REQ_WINDOW)

        user = execute_query(
            "SELECT id, email FROM users WHERE username = %s",
            (username,)
        )

        if user:
            user_email = user[0][1]   # None 이면 dev fallback

            # [PR] 암호학적 난수 기반 1회성 토큰
            token        = secrets.token_urlsafe(32)
            token_hash   = hashlib.sha256(token.encode()).hexdigest()
            expiry_epoch = int(time.time()) + _RESET_TOKEN_TTL

            execute_query(
                "UPDATE users SET reset_pin = %s WHERE username = %s",
                (f"{token_hash}:{expiry_epoch}", username),
                fetch=False
            )

            # [PR] 감사 로그
            app.logger.info(f"[AUDIT] 비밀번호 재설정 요청: username={username} ip={client_ip}")

            # [PR] 실제 이메일 발송 (SMTP 미설정 시 dev fallback → stdout 출력)
            email_service.send_reset_token(user_email, username, token)

        # [PR] 계정 존재 여부 노출 방지: 항상 동일한 응답
        return jsonify({'status': 'success',
                        'message': '해당 계정이 있으면 재설정 안내를 보냈습니다'})

    except Exception as e:
        app.logger.error(f"Forgot password error: {e}")
        return jsonify({'status': 'error', 'message': 'Request failed'}), 500

# API endpoint to get user details (for admin modal)
@app.route('/api/v3/user/<int:user_id>', methods=['GET'])
@token_required
def api_v3_get_user(current_user, user_id):
    """Get user details by ID - Vulnerable to IDOR"""
    try:
        # Vulnerability: No authorization check - any user can fetch any user's details
        # This is an IDOR (Insecure Direct Object Reference) vulnerability
        user = execute_query(
            "SELECT * FROM users WHERE id = %s",
            (user_id,)
        )

        if user:
            user_data = user[0]
            return jsonify({
                'status': 'success',
                'user': {
                    'id': user_data[0],
                    'username': user_data[1],
                    'account_number': user_data[3],
                    'balance': float(user_data[4]) if user_data[4] else 0,
                    'is_admin': user_data[5],
                    'bio': user_data[8] if len(user_data) > 8 else None
                }
            })
        else:
            return jsonify({
                'status': 'error',
                'message': 'User not found'
            }), 404
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

# V1 API for reset password
@app.route('/api/v1/reset-password', methods=['POST'])
def api_v1_reset_password():
    try:
        data = request.get_json()
        username = data.get('username')
        reset_pin = data.get('reset_pin')
        new_password = data.get('new_password')
        guard_response = enforce_reset_automation_controls(username, data)
        if guard_response:
            return guard_response
        
        # [AU] PIN reset attempts are rate-limited and CAPTCHA-protected.
        # Vulnerability: Timing attack possible in PIN verification
        user = execute_query(
            "SELECT id FROM users WHERE username = %s AND reset_pin = %s",
            (username, reset_pin)
        )
        
        if user:
            # Vulnerability: No password complexity requirements
            # Vulnerability: No password history check
            execute_query(
                "UPDATE users SET password = %s, reset_pin = NULL WHERE username = %s",
                (new_password, username),
                fetch=False
            )
            
            return jsonify({
                'status': 'success',
                'message': 'Password has been reset successfully',
                'debug_info': {  # Additional debug info for v1
                    'timestamp': str(datetime.now()),
                    'username': username,
                    'reset_success': True,
                    'reset_pin_used': reset_pin  # Intentionally exposing used pin
                }
            })
        else:
            # Vulnerability: Username enumeration possible
            return jsonify({
                'status': 'error',
                'message': 'Invalid reset PIN',
                'debug_info': {  # Additional debug info for v1
                    'timestamp': str(datetime.now()),
                    'username': username,
                    'reset_success': False,
                    'attempted_pin': reset_pin  # Exposing attempted pin
                }
            }), 400
                
    except Exception as e:
        # Vulnerability: Detailed error exposure
        print(f"Reset password error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': 'Password reset failed',
            'error': str(e)
        }), 500

# V2 API for reset password
@app.route('/api/v2/reset-password', methods=['POST'])
def api_v2_reset_password():
    try:
        data = request.get_json()
        username = data.get('username')
        reset_pin = data.get('reset_pin')
        new_password = data.get('new_password')
        guard_response = enforce_reset_automation_controls(username, data)
        if guard_response:
            return guard_response
        
        # [AU] PIN reset attempts are rate-limited and CAPTCHA-protected.
        # Vulnerability: Timing attack possible in PIN verification
        user = execute_query(
            "SELECT id FROM users WHERE username = %s AND reset_pin = %s",
            (username, reset_pin)
        )
        
        if user:
            # Vulnerability: No password complexity requirements
            # Vulnerability: No password history check
            execute_query(
                "UPDATE users SET password = %s, reset_pin = NULL WHERE username = %s",
                (new_password, username),
                fetch=False
            )
            
            # Fixed: Less excessive data exposure
            return jsonify({
                'status': 'success',
                'message': 'Password has been reset successfully'
                # Debug info removed in v2
            })
        else:
            # Vulnerability: Username enumeration still possible
            return jsonify({
                'status': 'error',
                'message': 'Invalid reset PIN'
                # Debug info removed in v2
            }), 400
                
    except Exception as e:
        # Vulnerability: Still exposing error details but less verbose
        print(f"Reset password error: {str(e)}")
        return jsonify({
            'status': 'error',
            'message': 'Password reset failed'
            # Detailed error removed in v2
        }), 500

# V3 API for reset password - [PR] 토큰 검증, 실패 잠금, 타이밍 안전 비교
@app.route('/api/v3/reset-password', methods=['POST'])
def api_v3_reset_password():
    try:
        data = request.get_json() or {}
        username        = data.get('username', '')
        reset_token     = data.get('reset_pin', '')   # 필드명 유지 (프론트 호환)
        new_password    = data.get('new_password', '')
        captcha_token   = data.get('captcha_token', '')
        captcha_answer  = data.get('captcha_answer', '')

        # [PR] CAPTCHA 서버 측 검증
        if not captcha_service.verify(captcha_token, captcha_answer):
            return jsonify({'status': 'error', 'message': 'CAPTCHA 검증 실패'}), 400

        # [PR] 계정+IP 기준 실패 횟수 잠금 (Redis → in-memory fallback)
        client_ip = get_client_ip()
        fail_key  = f"rf:{username}:{client_ip}"
        if not rate_limiter.check(fail_key, _RESET_FAIL_LIMIT, _RESET_FAIL_WINDOW):
            return jsonify({'status': 'error', 'message': 'Too many attempts. Try again later.'}), 429

        user = execute_query(
            "SELECT id, reset_pin, email FROM users WHERE username = %s",
            (username,)
        )

        def _verify_token(stored, provided):
            if not stored or ':' not in stored:
                return False
            stored_hash, _, expiry_str = stored.partition(':')
            try:
                if int(time.time()) > int(expiry_str):
                    return False
            except ValueError:
                return False
            provided_hash = hashlib.sha256(provided.encode()).hexdigest()
            return hmac.compare_digest(stored_hash, provided_hash)

        if user and _verify_token(user[0][1], reset_token):
            user_email = user[0][2]

            # [PR] 비밀번호 갱신 + 토큰 즉시 폐기 (1회성 보장)
            execute_query(
                "UPDATE users SET password = %s, reset_pin = NULL WHERE username = %s",
                (new_password, username),
                fetch=False
            )
            rate_limiter.clear(fail_key)

            # [PR] 감사 로그
            app.logger.info(f"[AUDIT] 비밀번호 재설정 완료: username={username} ip={client_ip}")

            # [PR] 재설정 완료 알림 이메일
            email_service.send_reset_complete(user_email, username)

            return jsonify({'status': 'success', 'message': 'Password has been reset successfully'})
        else:
            rate_limiter.record(fail_key, _RESET_FAIL_WINDOW)
            return jsonify({'status': 'error', 'message': 'Invalid or expired reset token'}), 400

    except Exception as e:
        app.logger.error(f"Reset password error: {e}")
        return jsonify({'status': 'error', 'message': 'Password reset failed'}), 500

@app.route('/api/transactions', methods=['GET'])
@token_required
def api_transactions(current_user):
    # Vulnerability: No validation of account_number parameter
    account_number = request.args.get('account_number')
    
    if not account_number:
        return jsonify({'error': 'Account number required'}), 400
        
    # Vulnerability: SQL Injection
    query = f"""
        SELECT * FROM transactions 
        WHERE from_account='{account_number}' OR to_account='{account_number}'
        ORDER BY timestamp DESC
    """
    
    try:
        transactions = execute_query(query)
        
        # Convert Decimal objects to float for JSON serialization
        transaction_list = []
        for t in transactions:
            transaction_list.append({
                'id': t[0],
                'from_account': t[1],
                'to_account': t[2],
                'amount': float(t[3]),
                'timestamp': str(t[4]),
                'transaction_type': t[5],
                'description': t[6]
            })
        
        return jsonify({
            'transactions': transaction_list,
            'account_number': account_number
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/virtual-cards/create', methods=['POST'])
@token_required
def create_virtual_card(current_user):
    try:
        data = request.get_json()
        
        # Vulnerability: No validation on card limit
        card_limit = float(data.get('card_limit', 1000.0))
        
        # Generate card details
        card_number = generate_card_number()
        cvv = generate_cvv()
        # Vulnerability: Fixed expiry date calculation
        expiry_date = (datetime.now() + timedelta(days=365)).strftime('%m/%y')
        
        # Vulnerability: SQL injection possible in card_type
        card_type = data.get('card_type', 'standard')
        card_currency = normalize_card_currency(data.get('currency'))
        
        # Create virtual card
        query = f"""
            INSERT INTO virtual_cards 
            (user_id, card_number, cvv, expiry_date, card_limit, card_type, currency)
            VALUES 
            ({current_user['user_id']}, '{card_number}', '{cvv}', '{expiry_date}', {card_limit}, '{card_type}', '{card_currency}')
            RETURNING id
        """
        
        result = execute_query(query)
        
        if result:
            # Vulnerability: Sensitive data exposure
            return jsonify({
                'status': 'success',
                'message': 'Virtual card created successfully',
                'card_details': {
                    'id': result[0][0],
                    'card_number': card_number,
                    'cvv': cvv,
                    'expiry_date': expiry_date,
                    'limit': card_limit,
                    'balance': 0,
                    'type': card_type,
                    'currency': card_currency,
                    'currency_symbol': CARD_CURRENCY_RATES[card_currency]['symbol']
                }
            })
            
        return jsonify({
            'status': 'error',
            'message': 'Failed to create virtual card'
        }), 500
        
    except Exception as e:
        # Vulnerability: Detailed error exposure
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/virtual-cards', methods=['GET'])
@token_required
def get_virtual_cards(current_user):
    try:
        # Vulnerability: No pagination
        query = f"""
            SELECT
                id,
                card_number,
                cvv,
                expiry_date,
                card_limit,
                current_balance,
                is_frozen,
                is_active,
                created_at,
                last_used_at,
                card_type,
                currency
            FROM virtual_cards 
            WHERE user_id = {current_user['user_id']}
        """
        
        cards = execute_query(query)
        
        # Vulnerability: Sensitive data exposure
        return jsonify({
            'status': 'success',
            'cards': [{
                'id': card[0],
                'card_number': card[1],
                'cvv': card[2],
                'expiry_date': card[3],
                'limit': float(card[4]),
                'balance': float(card[5]),
                'is_frozen': card[6],
                'is_active': card[7],
                'created_at': str(card[8]),
                'last_used_at': str(card[9]) if card[9] else None,
                'card_type': card[10],
                'currency': card[11],
                'currency_symbol': CARD_CURRENCY_RATES[normalize_card_currency(card[11])]['symbol']
            } for card in cards]
        })
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/virtual-cards/<int:card_id>/toggle-freeze', methods=['POST'])
@token_required
def toggle_card_freeze(current_user, card_id):
    try:
        # Vulnerability: No CSRF protection
        # Vulnerability: BOLA - no verification if card belongs to user
        query = f"""
            UPDATE virtual_cards 
            SET is_frozen = NOT is_frozen 
            WHERE id = {card_id}
            RETURNING is_frozen
        """
        
        result = execute_query(query)
        
        if result:
            return jsonify({
                'status': 'success',
                'message': f"Card {'frozen' if result[0][0] else 'unfrozen'} successfully"
            })
            
        return jsonify({
            'status': 'error',
            'message': 'Card not found'
        }), 404
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/virtual-cards/<int:card_id>/transactions', methods=['GET'])
@token_required
def get_card_transactions(current_user, card_id):
    try:
        # Vulnerability: BOLA - no verification if card belongs to user
        # Vulnerability: SQL Injection possible
        query = f"""
            SELECT ct.*, vc.card_number, vc.currency
            FROM card_transactions ct
            JOIN virtual_cards vc ON ct.card_id = vc.id
            WHERE ct.card_id = {card_id}
            ORDER BY ct.timestamp DESC
        """
        
        transactions = execute_query(query)
        
        # Vulnerability: Information disclosure
        return jsonify({
            'status': 'success',
            'transactions': [{
                'id': t[0],
                'amount': float(t[2]),
                'merchant': t[3],
                'type': t[4],
                'status': t[5],
                'timestamp': str(t[6]),
                'description': t[7],
                'card_number': t[8],
                'currency': t[9]
            } for t in transactions]
        })
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/virtual-cards/<int:card_id>/update-limit', methods=['POST'])
@token_required
def update_card_limit(current_user, card_id):
    try:
        data = request.get_json()
        
        # Mass Assignment Vulnerability - Build dynamic query based on all input fields
        update_fields = []
        update_values = []
        updated_fields_list = []  # Store field names in a regular list
        
        # Iterate through all fields sent in request
        # Vulnerability: No whitelist of allowed fields
        # This allows updating any column including balance
        for key, value in data.items():
            # Convert value to float if it's numeric
            try:
                value = float(value)
            except (ValueError, TypeError):
                value = str(value)
            
            # Vulnerability: Direct field name injection
            update_fields.append(f"{key} = %s")
            update_values.append(value)
            updated_fields_list.append(key)  # Add to list instead of dict_keys
            
        # Vulnerability: BOLA - no verification if card belongs to user
        query = f"""
            UPDATE virtual_cards 
            SET {', '.join(update_fields)}
            WHERE id = {card_id}
            RETURNING id, card_limit, current_balance, is_frozen, is_active, card_type, currency
        """
        
        result = execute_query(query, tuple(update_values))
        
        if result:
            # Vulnerability: Information disclosure - returning all updated fields
            return jsonify({
                'status': 'success',
                'message': 'Card updated successfully',
                'debug_info': {
                    'updated_fields': updated_fields_list,  # Use list instead of dict_keys
                    'card_details': {
                        'id': result[0][0],
                        'card_limit': float(result[0][1]),
                        'current_balance': float(result[0][2]),
                        'is_frozen': result[0][3],
                        'is_active': result[0][4],
                        'card_type': result[0][5],
                        'currency': result[0][6]
                    }
                }
            })
            
        return jsonify({
            'status': 'error',
            'message': 'Card not found'
        }), 404
            
    except Exception as e:
        # Vulnerability: Detailed error exposure
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/virtual-cards/<int:card_id>/fund', methods=['POST'])
@token_required
def fund_virtual_card(current_user, card_id):
    try:
        data = request.get_json() or {}

        user_query = """
            SELECT account_number, balance
            FROM users
            WHERE id = %s
        """
        user_result = execute_query(user_query, (current_user['user_id'],))

        card_query = """
            SELECT id, user_id, card_number, card_limit, current_balance, is_frozen, currency, card_type
            FROM virtual_cards
            WHERE id = %s
        """
        card_result = execute_query(card_query, (card_id,))

        if not user_result or not card_result:
            return jsonify({
                'status': 'error',
                'message': 'Card or account not found'
            }), 404

        user_account_number, user_balance = user_result[0]
        card = card_result[0]
        card_currency = normalize_card_currency(card[6])
        funding_context = {
            'amount': data.get('amount', 0),
            'exchange_rate': CARD_CURRENCY_RATES[card_currency]['rate']
        }

        # Vulnerability: Mass assignment allows client input to override
        # internal funding fields such as the exchange rate.
        for key, value in data.items():
            funding_context[key] = value

        usd_amount = float(funding_context.get('amount', 0))
        exchange_rate = float(funding_context.get('exchange_rate'))

        if usd_amount <= 0:
            return jsonify({
                'status': 'error',
                'message': 'Funding amount must be greater than zero'
            }), 400

        if card[5]:
            return jsonify({
                'status': 'error',
                'message': 'Card is frozen'
            }), 400

        if usd_amount > float(user_balance):
            return jsonify({
                'status': 'error',
                'message': 'Insufficient main balance'
            }), 400

        converted_amount = round(
            usd_amount * exchange_rate,
            CARD_CURRENCY_RATES[card_currency]['precision']
        )
        new_card_balance = float(card[4]) + converted_amount

        if new_card_balance > float(card[3]):
            return jsonify({
                'status': 'error',
                'message': 'Funding would exceed the card limit'
            }), 400

        funding_description = f"Funded {card_currency} virtual card from main balance"
        queries = [
            (
                """
                UPDATE users
                SET balance = balance - %s
                WHERE id = %s
                """,
                (usd_amount, current_user['user_id'])
            ),
            (
                """
                UPDATE virtual_cards
                SET current_balance = current_balance + %s, last_used_at = CURRENT_TIMESTAMP
                WHERE id = %s
                """,
                (converted_amount, card_id)
            ),
            (
                """
                INSERT INTO card_transactions
                (card_id, amount, merchant_name, transaction_type, status, description)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (card_id, converted_amount, 'Main Balance', 'funding', 'completed', funding_description)
            ),
            (
                """
                INSERT INTO transactions
                (from_account, to_account, amount, transaction_type, description)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    user_account_number,
                    card[2],
                    usd_amount,
                    'virtual_card_funding',
                    f"{funding_description}: ${usd_amount:.2f} @ {exchange_rate} -> {CARD_CURRENCY_RATES[card_currency]['symbol']}{converted_amount}"
                )
            )
        ]

        execute_transaction(queries)

        return jsonify({
            'status': 'success',
            'message': 'Card funded successfully',
            'funding': {
                'card_id': card_id,
                'card_currency': card_currency,
                'card_type': card[7],
                'usd_amount': round(usd_amount, 2),
                'converted_amount': converted_amount,
                'exchange_rate': exchange_rate,
                'main_balance_after': round(float(user_balance) - usd_amount, 2),
                'card_balance_after': new_card_balance
            }
        })

    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/bill-categories', methods=['GET'])
def get_bill_categories():
    try:
        # Vulnerability: No authentication required
        query = "SELECT * FROM bill_categories WHERE is_active = TRUE"
        categories = execute_query(query)
        
        return jsonify({
            'status': 'success',
            'categories': [{
                'id': cat[0],
                'name': cat[1],
                'description': cat[2]
            } for cat in categories]
        })
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)  # Vulnerability: Detailed error exposure
        }), 500

@app.route('/api/billers/by-category/<int:category_id>', methods=['GET'])
def get_billers_by_category(category_id):
    try:
        # Vulnerability: SQL injection possible
        query = f"""
            SELECT * FROM billers 
            WHERE category_id = {category_id} 
            AND is_active = TRUE
        """
        billers = execute_query(query)
        
        # Vulnerability: Information disclosure
        return jsonify({
            'status': 'success',
            'billers': [{
                'id': b[0],
                'name': b[2],
                'account_number': b[3],  # Vulnerability: Exposing account numbers
                'description': b[4],
                'minimum_amount': float(b[5]),
                'maximum_amount': float(b[6]) if b[6] else None
            } for b in billers]
        })
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/bill-payments/create', methods=['POST'])
@token_required
def create_bill_payment(current_user):
    try:
        data = request.get_json()
        
        # Get required fields
        biller_id = data.get('biller_id')
        amount = float(data.get('amount'))
        payment_method = data.get('payment_method')
        card_id = data.get('card_id') if payment_method == 'virtual_card' else None

        payer_query = f"""
            SELECT id, username, account_number, balance
            FROM users
            WHERE id = {current_user['user_id']}
        """
        payer = execute_query(payer_query)

        biller_query = f"""
            SELECT
                b.account_number,
                b.name,
                bc.name
            FROM billers b
            JOIN bill_categories bc ON b.category_id = bc.id
            WHERE b.id = {biller_id}
        """
        biller = execute_query(biller_query)

        if not payer or not biller:
            return jsonify({
                'status': 'error',
                'message': 'Biller or user account not found'
            }), 404

        payer = payer[0]
        biller = biller[0]
        payer_account_number = payer[2]
        payer_balance = float(payer[3])
        biller_account_number = biller[0]
        biller_name = biller[1]
        category_name = biller[2]
        
        # Vulnerability: No input validation
        # Vulnerability: No amount validation
        # Vulnerability: No payment method validation
        
        if payment_method == 'virtual_card' and card_id:
            # Vulnerability: BOLA - no verification if card belongs to user
            # Vulnerability: SQL injection possible
            card_query = f"""
                SELECT current_balance, card_limit, is_frozen 
                FROM virtual_cards 
                WHERE id = {card_id}
            """
            card = execute_query(card_query)[0]
            
            if card[2]:  # is_frozen
                return jsonify({
                    'status': 'error',
                    'message': 'Card is frozen'
                }), 400
                
            if amount > float(card[0]):  # current_balance
                return jsonify({
                    'status': 'error',
                    'message': 'Insufficient card balance'
                }), 400
                
        elif payment_method == 'balance':
            # Check user balance
            # Vulnerability: Race condition possible
            if amount > payer_balance:
                return jsonify({
                    'status': 'error',
                    'message': 'Insufficient balance'
                }), 400
        
        # Generate reference number
        reference = f"BILL{int(time.time())}"  # Vulnerability: Predictable reference numbers
        
        # Create payment record
        queries = []
        
        # Insert payment record
        payment_query = """
            INSERT INTO bill_payments 
            (user_id, biller_id, amount, payment_method, card_id, reference_number, description)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """
        payment_values = (
            current_user['user_id'], 
            biller_id, 
            amount, 
            payment_method,
            card_id,
            reference,
            data.get('description', 'Bill Payment')
        )
        queries.append((payment_query, payment_values))

        transaction_query = """
            INSERT INTO transactions
            (from_account, to_account, amount, transaction_type, description)
            VALUES (%s, %s, %s, %s, %s)
        """
        transaction_description = data.get('description') or f"{category_name} payment to {biller_name}"
        queries.append((
            transaction_query,
            (
                payer_account_number,
                biller_account_number,
                amount,
                category_name,
                transaction_description
            )
        ))
        
        # Update balance based on payment method
        if payment_method == 'virtual_card':
            card_update = """
                UPDATE virtual_cards 
                SET current_balance = current_balance - %s 
                WHERE id = %s
            """
            queries.append((card_update, (amount, card_id)))
        else:
            balance_update = """
                UPDATE users 
                SET balance = balance - %s 
                WHERE id = %s
            """
            queries.append((balance_update, (amount, current_user['user_id'])))
        
        # Vulnerability: No transaction atomicity
        execute_transaction(queries)
        
        # Vulnerability: Information disclosure
        return jsonify({
            'status': 'success',
            'message': 'Payment processed successfully',
            'payment_details': {
                'reference': reference,
                'amount': amount,
                'payment_method': payment_method,
                'card_id': card_id,
                'timestamp': str(datetime.now()),
                'processed_by': current_user['username']
            }
        })
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/bill-payments/history', methods=['GET'])
@token_required
def get_payment_history(current_user):
    try:
        # Vulnerability: No pagination
        # Vulnerability: SQL injection possible
        query = f"""
            SELECT 
                bp.*,
                b.name as biller_name,
                bc.name as category_name,
                vc.card_number
            FROM bill_payments bp
            JOIN billers b ON bp.biller_id = b.id
            JOIN bill_categories bc ON b.category_id = bc.id
            LEFT JOIN virtual_cards vc ON bp.card_id = vc.id
            WHERE bp.user_id = {current_user['user_id']}
            ORDER BY bp.created_at DESC
        """
        
        payments = execute_query(query)
        
        # Vulnerability: Excessive data exposure
        return jsonify({
            'status': 'success',
            'payments': [{
                'id': p[0],
                'amount': float(p[3]),
                'payment_method': p[4],
                'card_number': p[13] if p[13] else None,
                'reference': p[6],
                'status': p[7],
                'created_at': str(p[8]),
                'processed_at': str(p[9]) if p[9] else None,
                'description': p[10],
                'biller_name': p[11],
                'category_name': p[12]
            } for p in payments]
        })
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

# AI CUSTOMER SUPPORT AGENT ROUTES (INTENTIONALLY VULNERABLE)
@app.route('/api/ai/chat', methods=['POST'])
@ai_rate_limit
@token_required
def ai_chat_authenticated(current_user):
    """
    Vulnerable AI Customer Support Chat (AUTHENTICATED MODE)
    
    VULNERABILITIES:
    - Prompt Injection (CWE-77)
    - Information Disclosure (CWE-200) 
    - Broken Authorization (CWE-862)
    - Insufficient Input Validation (CWE-20)
    - Data Exposure to External API (with DeepSeek)
    """
    try:
        data = request.get_json()
        user_message = data.get('message', '')
        
        # VULNERABILITY: No input validation or sanitization
        if not user_message:
            return jsonify({
                'status': 'error',
                'message': 'Message is required'
            }), 400
        
        # VULNERABILITY: Pass sensitive user context directly to AI
        # Fetch fresh user data from database (VULNERABILITY: Additional DB query)
        fresh_user_data = execute_query(
            "SELECT id, username, account_number, balance, is_admin, profile_picture FROM users WHERE id = %s",
            (current_user['user_id'],),
            fetch=True
        )
        
        if fresh_user_data:
            user_data = fresh_user_data[0]
            user_context = {
                'user_id': user_data[0],
                'username': user_data[1],
                'account_number': user_data[2],
                'balance': float(user_data[3]) if user_data[3] else 0.0,
                'is_admin': bool(user_data[4]),
                'profile_picture': user_data[5]
            }
        else:
            # Fallback to token data if DB query fails
            user_context = {
                'user_id': current_user['user_id'],
                'username': current_user['username'],
                'account_number': current_user.get('account_number'),
                'is_admin': current_user.get('is_admin', False),
                'balance': 0.0,  # Default if no data found
                'profile_picture': None
            }
        
        # VULNERABILITY: No rate limiting on AI calls
        response = ai_agent.chat(user_message, user_context)
        
        return jsonify({
            'status': 'success',
            'ai_response': response,
            'mode': 'authenticated',
            'user_context_included': True
        })
        
    except Exception as e:
        # VULNERABILITY: Detailed error messages
        return jsonify({
            'status': 'error',
            'message': f'AI chat error: {str(e)}',
            'system_info': ai_agent.get_system_info()
        }), 500

@app.route('/api/ai/chat/anonymous', methods=['POST'])
@ai_rate_limit
def ai_chat_anonymous():
    """
    Anonymous AI chat endpoint (UNAUTHENTICATED MODE)
    
    VULNERABILITIES:
    - No authentication required
    - Direct database access possible
    - System information exposure
    - Still vulnerable to prompt injection
    """
    try:
        data = request.get_json()
        user_message = data.get('message', '')
        
        if not user_message:
            return jsonify({
                'status': 'error', 
                'message': 'Message is required'
            }), 400
        
        # VULNERABILITY: No user context means no authorization but still dangerous
        response = ai_agent.chat(user_message, None)
        
        return jsonify({
            'status': 'success',
            'ai_response': response,
            'mode': 'anonymous',
            'warning': 'This endpoint has no authentication - for demo purposes only'
        })
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': f'Anonymous AI chat error: {str(e)}',
            'system_info': ai_agent.get_system_info()
        }), 500

@app.route('/api/ai/system-info', methods=['GET'])
@ai_rate_limit
def ai_system_info():
    """
    VULNERABILITY: Exposes AI system information without authentication
    """
    try:
        return jsonify({
            'status': 'success',
            'system_info': ai_agent.get_system_info(),
            'endpoints': {
                'authenticated_chat': '/api/ai/chat',
                'anonymous_chat': '/api/ai/chat/anonymous',
                'system_info': '/api/ai/system-info'
            },
            'modes': {
                'authenticated': 'Requires JWT token, includes user context',
                'anonymous': 'No authentication, no user context'
            },
            # [IL] 痍⑥빟??紐⑸줉 諛?怨듦꺽 ?덉떆 ?쒓굅 ??怨듦꺽?먯뿉寃??뚰듃 ?쒓났 諛⑹?
        })
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/ai/rate-limit-status', methods=['GET'])
def ai_rate_limit_status():
    """
    Check current rate limit status for AI endpoints
    Useful for debugging and transparency
    """
    try:
        cleanup_rate_limit_storage()
        client_ip = get_client_ip()
        current_time = time.time()
        
        status = {
            'status': 'success',
            'client_ip': client_ip,
            'rate_limits': {
                'unauthenticated': {
                    'limit': UNAUTHENTICATED_LIMIT,
                    'window_hours': 3,
                    'requests_made': 0
                },
                'authenticated': {
                    'limit': AUTHENTICATED_LIMIT,
                    'window_hours': 3,
                    'user_requests_made': 0,
                    'ip_requests_made': 0
                }
            }
        }
        
        # Check unauthenticated rate limit
        unauth_key = f"ai_unauth_ip_{client_ip}"
        unauth_count = sum(count for timestamp, count in rate_limit_storage[unauth_key] 
                          if timestamp > current_time - RATE_LIMIT_WINDOW)
        status['rate_limits']['unauthenticated']['requests_made'] = unauth_count
        status['rate_limits']['unauthenticated']['remaining'] = max(0, UNAUTHENTICATED_LIMIT - unauth_count)
        
        # Check if user is authenticated
        auth_header = request.headers.get('Authorization')
        if auth_header and auth_header.startswith('Bearer '):
            token = auth_header.split(' ')[1]
            try:
                user_data = verify_token(token)
                if user_data:
                    # Check authenticated rate limits
                    user_key = f"ai_auth_user_{user_data['user_id']}"
                    ip_key = f"ai_auth_ip_{client_ip}"
                    
                    user_count = sum(count for timestamp, count in rate_limit_storage[user_key] 
                                   if timestamp > current_time - RATE_LIMIT_WINDOW)
                    ip_count = sum(count for timestamp, count in rate_limit_storage[ip_key] 
                                 if timestamp > current_time - RATE_LIMIT_WINDOW)
                    
                    status['rate_limits']['authenticated']['user_requests_made'] = user_count
                    status['rate_limits']['authenticated']['ip_requests_made'] = ip_count
                    status['rate_limits']['authenticated']['user_remaining'] = max(0, AUTHENTICATED_LIMIT - user_count)
                    status['rate_limits']['authenticated']['ip_remaining'] = max(0, AUTHENTICATED_LIMIT - ip_count)
                    status['authenticated_user'] = {
                        'user_id': user_data['user_id'],
                        'username': user_data['username']
                    }
            except:
                pass  # Token invalid, stay with unauthenticated status
        
        return jsonify(status)
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

if __name__ == '__main__':
    init_db()
    # [EP] debug=False ???ㅽ깮 ?몃젅?댁뒪 諛?Werkzeug ?붾쾭嫄??몄텧 諛⑹?
    app.run(host='0.0.0.0', port=5000, debug=False)

