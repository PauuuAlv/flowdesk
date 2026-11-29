"""Recupera temporalmente la contraseña de una cuenta administradora de tenant.

Solo actúa cuando ambas variables TENANT_ADMIN_RECOVERY_EMAIL y
TENANT_ADMIN_RECOVERY_PASSWORD están configuradas. Después de un despliegue
exitoso deben retirarse del ambiente para evitar futuros restablecimientos.
"""

from app.core.config import settings
from app.core.database import SessionLocal
from app.repositories.user_repository import UserRepository
from app.security.password import hash_password


def recover_tenant_admin() -> None:
    email = (settings.TENANT_ADMIN_RECOVERY_EMAIL or "").strip().lower()
    password = settings.TENANT_ADMIN_RECOVERY_PASSWORD or ""
    if not email or not password:
        print("[recovery] Recuperación de administrador de tenant desactivada.")
        return

    db = SessionLocal()
    try:
        user = UserRepository(db).find_by_email_any_tenant(db, email)
        if not user:
            print(f"[recovery] No existe una cuenta de tenant para '{email}'.")
            return

        user.hashed_password = hash_password(password)
        user.invitation_token_hash = None
        user.invitation_expires_at = None
        db.commit()
        print(f"[recovery] Contraseña de la cuenta '{email}' actualizada correctamente.")
    finally:
        db.close()


if __name__ == "__main__":
    recover_tenant_admin()
