"""
[PR] Redis 기반 Rate Limiter — in-memory fallback 포함
환경변수:
  REDIS_URL - Redis 연결 URL (예: redis://localhost:6379/0)
              미설정 시 in-memory defaultdict 로 폴백, 운영 경고 로그 출력
"""
import os
import time
import logging
from collections import defaultdict

logger = logging.getLogger(__name__)

_REDIS_URL    = os.getenv('REDIS_URL', '')
_redis_client = None
_redis_ok     = False   # 연결 성공 여부
_warned       = False   # 경고 1회만 출력


def _get_redis():
    global _redis_client, _redis_ok, _warned
    if _redis_ok:
        return _redis_client
    if not _REDIS_URL:
        if not _warned:
            logger.warning(
                "[RATE-LIMIT] REDIS_URL 미설정 — in-memory fallback 사용 중. "
                "운영 환경에서는 Redis 를 반드시 설정하세요 (멀티 프로세스/재시작 시 우회 위험)."
            )
            _warned = True
        return None
    try:
        import redis as _redis
        _redis_client = _redis.from_url(_REDIS_URL, decode_responses=True, socket_timeout=1)
        _redis_client.ping()
        _redis_ok = True
        logger.info(f"[RATE-LIMIT] Redis 연결 성공: {_REDIS_URL}")
        return _redis_client
    except Exception as e:
        logger.error(f"[RATE-LIMIT] Redis 연결 실패({e}) — in-memory fallback 사용")
        return None


_mem: dict = defaultdict(list)


def check(key: str, limit: int, window: int) -> bool:
    """True=허용, False=차단. key 에 네임스페이스 포함 권장 (e.g. 'rr:1.2.3.4')."""
    r = _get_redis()
    now = time.time()
    if r is not None:
        try:
            pipe = r.pipeline()
            pipe.zremrangebyscore(key, 0, now - window)
            pipe.zcard(key)
            _, count = pipe.execute()
            return int(count) < limit
        except Exception as e:
            logger.error(f"[RATE-LIMIT] Redis check 오류({e}) — 허용 처리")
            return True
    else:
        _mem[key] = [t for t in _mem[key] if t > now - window]
        return len(_mem[key]) < limit


def record(key: str, window: int):
    """이벤트 기록."""
    r = _get_redis()
    now = time.time()
    if r is not None:
        try:
            pipe = r.pipeline()
            pipe.zadd(key, {str(now): now})
            pipe.expire(key, int(window) + 1)
            pipe.execute()
        except Exception as e:
            logger.error(f"[RATE-LIMIT] Redis record 오류({e})")
    else:
        _mem[key].append(now)


def clear(key: str):
    """카운터 초기화 (성공 후 실패 잠금 해제용)."""
    r = _get_redis()
    if r is not None:
        try:
            r.delete(key)
        except Exception:
            pass
    else:
        _mem.pop(key, None)
