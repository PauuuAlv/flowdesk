"""Recupera temporalmente una cuenta administradora de tenant.

Solo actúa cuando ambas variables TENANT_ADMIN_RECOVERY_EMAIL y
TENANT_ADMIN_RECOVERY_PASSWORD están configuradas. Después de un despliegue
exitoso deben retirarse del ambiente para evitar futuros restablecimientos.
"""

from app.core.config import settings
from app.core.permissions import ADMIN_ROLE_KEY
from app.core.database import SessionLocal
from app.models.tenant import Tenant
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.security.password import hash_password
from app.services.access_control import get_template_role
from sqlalchemy import func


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
            tenants = (
                db.query(Tenant)
                .filter((Tenant.billing_email == email) | (Tenant.contact_email == email))
                .all()
            )
            tenant_reference = (settings.TENANT_ADMIN_RECOVERY_TENANT or "").strip().lower()
            if not tenants and tenant_reference:
                tenants = (
                    db.query(Tenant)
                    .filter(
                        (func.lower(Tenant.name) == tenant_reference)
                        | (func.lower(Tenant.slug) == tenant_reference)
                    )
                    .all()
                )
            if len(tenants) != 1:
                print(
                    f"[recovery] No se pudo identificar un único tenant para '{email}' "
                    f"(coincidencias: {len(tenants)})."
                )
                return

            tenant = tenants[0]
            role = get_template_role(db, tenant.id, ADMIN_ROLE_KEY)
            if not role:
                print(f"[recovery] El tenant '{tenant.slug}' no tiene un rol administrador.")
                return

            user = User(
                tenant_id=tenant.id,
                email=email,
                full_name="Paulina Alvarado",
                role_id=role.id,
                status="active",
                hashed_password=hash_password(password),
                invited_by_user_id=None,
            )
            db.add(user)
            db.commit()
            print(
                f"[recovery] Cuenta administradora '{email}' reconstruida "
                f"para el tenant '{tenant.slug}'."
            )
            return

        user.hashed_password = hash_password(password)
        user.status = "active"
        user.invitation_token_hash = None
        user.invitation_expires_at = None
        db.commit()
        print(f"[recovery] Contraseña de la cuenta '{email}' actualizada correctamente.")
    finally:
        db.close()


if __name__ == "__main__":
    recover_tenant_admin()
