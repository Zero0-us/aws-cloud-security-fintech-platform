"""
[PR] 이메일 발송 서비스 (SMTP / dev fallback)
환경변수:
  SMTP_HOST        - SMTP 서버 (미설정 시 dev fallback 동작)
  SMTP_PORT        - 포트 (기본 587)
  SMTP_USER        - 인증 계정
  SMTP_PASSWORD    - 인증 비밀번호
  SMTP_FROM        - 발신 주소
  SMTP_USE_TLS     - STARTTLS 사용 여부 (기본 true)
  EMAIL_DEV_FALLBACK - SMTP 미설정 시 콘솔 출력 여부 (기본 true)
"""
import os
import smtplib
import logging
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)

SMTP_HOST       = os.getenv('SMTP_HOST', '')
SMTP_PORT       = int(os.getenv('SMTP_PORT', '587'))
SMTP_USER       = os.getenv('SMTP_USER', '')
SMTP_PASSWORD   = os.getenv('SMTP_PASSWORD', '')
SMTP_FROM       = os.getenv('SMTP_FROM', 'noreply@vulnbank.local')
SMTP_USE_TLS    = os.getenv('SMTP_USE_TLS', 'true').lower() == 'true'
EMAIL_DEV_FALLBACK = os.getenv('EMAIL_DEV_FALLBACK', 'true').lower() == 'true'

_ENABLED = bool(SMTP_HOST)


def send_email(to_address: str, subject: str, body_html: str, body_text: str = '') -> bool:
    """이메일 발송. 발송 실패는 내부 로그만 남기고 호출자에게는 bool 반환."""
    if not to_address:
        logger.warning(f"[EMAIL] 발송 대상 이메일 없음 — subject={subject}")
        if EMAIL_DEV_FALLBACK:
            print(f"[EMAIL-DEV] (no address) Subject: {subject}\n{body_text or body_html}", flush=True)
        return False

    if not _ENABLED:
        if EMAIL_DEV_FALLBACK:
            print(f"[EMAIL-DEV] To: {to_address}\nSubject: {subject}\n{body_text or body_html}", flush=True)
            return True
        logger.error("[EMAIL] SMTP 미설정이고 EMAIL_DEV_FALLBACK=false — 발송 건너뜀")
        return False

    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From']    = SMTP_FROM
        msg['To']      = to_address
        if body_text:
            msg.attach(MIMEText(body_text, 'plain', 'utf-8'))
        msg.attach(MIMEText(body_html, 'html', 'utf-8'))

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            if SMTP_USE_TLS:
                server.starttls()
            if SMTP_USER and SMTP_PASSWORD:
                server.login(SMTP_USER, SMTP_PASSWORD)
            server.sendmail(SMTP_FROM, [to_address], msg.as_string())

        logger.info(f"[EMAIL] 발송 성공: to={to_address}")
        return True
    except Exception as e:
        logger.error(f"[EMAIL] 발송 실패: to={to_address}, error={e}")
        return False


def send_reset_token(to_address: str, username: str, token: str) -> bool:
    subject   = "[VulnBank] 비밀번호 재설정 안내"
    body_text = (
        f"안녕하세요 {username}님,\n\n"
        f"비밀번호 재설정 토큰: {token}\n\n"
        "이 토큰은 15분간 유효합니다.\n"
        "본인이 요청하지 않은 경우 이 메일을 무시하세요.\n\n"
        "VulnBank 보안팀"
    )
    body_html = (
        f"<p>안녕하세요 <strong>{username}</strong>님,</p>"
        f"<p>비밀번호 재설정 토큰: <strong><code>{token}</code></strong></p>"
        "<p>이 토큰은 <strong>15분</strong>간 유효합니다.</p>"
        "<p>본인이 요청하지 않은 경우 이 메일을 무시하세요.</p>"
    )
    return send_email(to_address, subject, body_html, body_text)


def send_reset_complete(to_address: str, username: str) -> bool:
    subject   = "[VulnBank] 비밀번호가 변경되었습니다"
    body_text = (
        f"안녕하세요 {username}님,\n\n"
        "귀하의 계정 비밀번호가 방금 변경되었습니다.\n"
        "본인이 변경하지 않으셨다면 즉시 고객센터에 문의하세요.\n\n"
        "VulnBank 보안팀"
    )
    body_html = (
        f"<p>안녕하세요 <strong>{username}</strong>님,</p>"
        "<p>귀하의 계정 비밀번호가 방금 변경되었습니다.</p>"
        "<p><strong>본인이 변경하지 않으셨다면 즉시 고객센터에 문의하세요.</strong></p>"
    )
    return send_email(to_address, subject, body_html, body_text)
