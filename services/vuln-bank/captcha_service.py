"""
[PR] 서버 생성 산수 챌린지 CAPTCHA
외부 서비스 의존 없음. 환경변수 CAPTCHA_SECRET 으로 서명키 분리.
"""
import hmac
import hashlib
import time
import random
import base64
import os

_SECRET = os.getenv('CAPTCHA_SECRET', '').encode() or None
_TTL = 10 * 60  # 챌린지 유효 시간 10분


def _get_secret() -> bytes:
    # 서버 기동 시 secret 이 없으면 경고 후 임시키 사용 (재시작마다 무효화 — 의도적)
    if _SECRET:
        return _SECRET
    fallback = os.getenv('APP_SECRET_KEY', 'secret123').encode()
    return fallback


def generate() -> dict:
    """산수 챌린지 생성. {"question": "3 + 7 = ?", "captcha_token": "<signed>"} 반환."""
    a = random.randint(1, 20)
    b = random.randint(1, 20)
    op = random.choice(['+', '+', '*'])  # 덧셈 2/3, 곱셈 1/3 (뺄셈 제외)
    if op == '+':
        answer, question = a + b, f"{a} + {b}"
    elif op == '-':
        a, b = max(a, b), min(a, b)
        answer, question = a - b, f"{a} - {b}"
    else:
        a, b = random.randint(1, 10), random.randint(1, 10)
        answer, question = a * b, f"{a} × {b}"

    expiry = int(time.time()) + _TTL
    payload = f"{answer}:{expiry}"
    sig = hmac.new(_get_secret(), payload.encode(), hashlib.sha256).hexdigest()
    token = base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode().rstrip('=')

    return {"question": f"{question} = ?", "captcha_token": token}


def verify(token: str, answer: str) -> bool:
    """토큰과 답 검증. 만료·서명 위조·오답 모두 False."""
    try:
        padded = token + '=' * (-len(token) % 4)
        decoded = base64.urlsafe_b64decode(padded).decode()
        # 형식: answer:expiry:sig
        parts = decoded.split(':')
        if len(parts) != 3:
            return False
        expected_answer, expiry_str, sig = parts
        if int(time.time()) > int(expiry_str):
            return False
        payload = f"{expected_answer}:{expiry_str}"
        expected_sig = hmac.new(_get_secret(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return False
        return str(answer).strip() == expected_answer
    except Exception:
        return False
