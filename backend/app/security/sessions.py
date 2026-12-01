"""Refresh tokens con rotación y revocación (RNF-006, RF-004).

- Al iniciar sesión se crea una sesión (fila en refresh_sessions) y el refresh
  token lleva su id en `jti`.
- Cada /auth/refresh revoca la sesión usada y emite una nueva de la misma
  familia (rotación de un solo uso).
- Si llega un refresh token ya revocado, se asume robo y se revoca toda la
  familia: el atacante y el usuario legítimo deben volver a iniciar sesión.
- /auth/logout revoca la sesión; cambiar o restablecer la contraseña revoca
  todas las del usuario.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.crm_service import RefreshSession
from app.security.jwt import create_refresh_token

INVALID = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def issue(db: Session, user_id, tenant_id, *, family_id=None, user_agent: str | None = None) -> tuple[str, RefreshSession]:
    session = RefreshSession(
        id=uuid.uuid4(),
        user_id=user_id,
        tenant_id=tenant_id,
        family_id=family_id or uuid.uuid4(),
        expires_at=_now() + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS),
        user_agent=(user_agent or "")[:255] or None,
    )
    db.add(session)
    db.flush()
    return create_refresh_token(user_id, tenant_id, jti=session.id), session


def rotate(db: Session, token_data: dict, *, user_agent: str | None = None) -> tuple[str, RefreshSession]:
    """Valida la sesión del token y la cambia por una nueva. Lanza 401."""
    try:
        session_id = uuid.UUID(str(token_data.get("jti")))
    except (TypeError, ValueError):
        raise INVALID
    session = db.query(RefreshSession).filter(RefreshSession.id == session_id).with_for_update().first()
    if not session or str(session.user_id) != token_data.get("sub"):
        raise INVALID
    if session.revoked_at is not None:
        revoke_family(db, session.family_id)
        db.commit()
        raise INVALID
    if session.expires_at <= _now():
        raise INVALID
    token, new_session = issue(db, session.user_id, session.tenant_id, family_id=session.family_id, user_agent=user_agent)
    session.revoked_at = _now()
    session.replaced_by_id = new_session.id
    return token, new_session


def revoke(db: Session, token_data: dict) -> bool:
    try:
        session_id = uuid.UUID(str(token_data.get("jti")))
    except (TypeError, ValueError):
        return False
    session = db.query(RefreshSession).filter(RefreshSession.id == session_id).first()
    if not session or str(session.user_id) != token_data.get("sub"):
        return False
    if session.revoked_at is None:
        session.revoked_at = _now()
    return True


def revoke_family(db: Session, family_id) -> None:
    db.query(RefreshSession).filter(
        RefreshSession.family_id == family_id, RefreshSession.revoked_at.is_(None)
    ).update({RefreshSession.revoked_at: _now()}, synchronize_session=False)


def revoke_user(db: Session, user_id, *, except_family=None) -> None:
    query = db.query(RefreshSession).filter(RefreshSession.user_id == user_id, RefreshSession.revoked_at.is_(None))
    if except_family is not None:
        query = query.filter(RefreshSession.family_id != except_family)
    query.update({RefreshSession.revoked_at: _now()}, synchronize_session=False)
