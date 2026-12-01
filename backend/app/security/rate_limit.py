"""Límite de intentos fallidos de inicio de sesión (RNF-008).

Ventana deslizante en memoria por (IP, correo) y por IP:
- 5 intentos fallidos con el mismo correo desde la misma IP en 15 minutos, o
- 30 intentos fallidos desde una IP en 15 minutos
bloquean temporalmente (429) hasta que salga de la ventana el intento más
antiguo. Un inicio de sesión correcto limpia el contador de ese correo.

Es por proceso: con varias réplicas cada una lleva su cuenta (suficiente para
frenar fuerza bruta; para un límite global se movería a Redis).
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

WINDOW_SECONDS = 15 * 60
MAX_PER_ACCOUNT = 5
MAX_PER_IP = 30

_lock = threading.Lock()
_failures: dict[str, deque] = defaultdict(deque)


def client_ip(request: Request | None) -> str:
    if request is None:
        return "unknown"
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _keys(ip: str, email: str) -> tuple[str, str]:
    return f"acct:{ip}:{email.strip().lower()}", f"ip:{ip}"


def _prune(bucket: deque, now: float) -> None:
    while bucket and now - bucket[0] > WINDOW_SECONDS:
        bucket.popleft()


def check(ip: str, email: str) -> None:
    """Lanza 429 si la cuenta o la IP superaron su límite."""
    now = time.monotonic()
    account_key, ip_key = _keys(ip, email)
    with _lock:
        for key, limit in ((account_key, MAX_PER_ACCOUNT), (ip_key, MAX_PER_IP)):
            bucket = _failures[key]
            _prune(bucket, now)
            if len(bucket) >= limit:
                retry = int(WINDOW_SECONDS - (now - bucket[0])) + 1
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail={"code": "TOO_MANY_ATTEMPTS", "retry_after": retry},
                    headers={"Retry-After": str(retry)},
                )


def register_failure(ip: str, email: str) -> None:
    now = time.monotonic()
    with _lock:
        for key in _keys(ip, email):
            _failures[key].append(now)


def reset(ip: str, email: str) -> None:
    account_key, _ = _keys(ip, email)
    with _lock:
        _failures.pop(account_key, None)


def clear_all() -> None:
    """Solo para pruebas."""
    with _lock:
        _failures.clear()
