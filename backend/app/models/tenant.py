from sqlalchemy import Boolean, Column, DateTime, Integer, Numeric, String, Text, func

from app.models.base import BaseModel


class Tenant(BaseModel):
    """Cada empresa cliente del CRM es un Tenant.
    NO hereda TenantMixin (no tiene sentido que un tenant tenga tenant_id de sí mismo)."""

    __tablename__ = "tenants"

    name = Column(String(255), nullable=False)
    slug = Column(String(100), nullable=False, unique=True, index=True)
    is_active = Column(Boolean, nullable=False, default=True)
    legal_name = Column(String(255), nullable=True)
    tax_id = Column(String(20), nullable=True)
    contact_email = Column(String(255), nullable=True)
    billing_email = Column(String(255), nullable=True)
    contact_phone = Column(String(30), nullable=True)
    website = Column(String(255), nullable=True)
    logo_url = Column(String(500), nullable=True)
    address_line = Column(String(255), nullable=True)
    city = Column(String(100), nullable=True)
    state = Column(String(100), nullable=True)
    postal_code = Column(String(12), nullable=True)
    country = Column(String(80), nullable=False, default="México")
    currency = Column(String(3), nullable=False, default="MXN")
    default_tax_rate = Column(Numeric(5, 2), nullable=False, default=16)
    quote_validity_days = Column(Integer, nullable=False, default=15)
    quote_prefix = Column(String(12), nullable=False, default="COT")
    payment_instructions = Column(Text, nullable=True)
    plan_key = Column(String(30), nullable=False, default="basic", index=True)
    subscription_status = Column(String(30), nullable=False, default="trial", index=True)
    max_users = Column(Integer, nullable=False, default=5)
    max_clients = Column(Integer, nullable=False, default=100)
    max_products = Column(Integer, nullable=False, default=100)
    subscription_started_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    subscription_renews_at = Column(DateTime(timezone=True), nullable=True)
    billing_cycle = Column(String(20), nullable=False, default="monthly", server_default="monthly")
    trial_ends_at = Column(DateTime(timezone=True), nullable=True)
    grace_ends_at = Column(DateTime(timezone=True), nullable=True)
    cancel_at_period_end = Column(Boolean, nullable=False, default=False, server_default="false")
    # Comisiones de vendedores: porcentaje por defecto y si se calcula sobre la
    # utilidad o sobre la venta (sin IVA) de cada operación.
    commission_rate = Column(Numeric(5, 2), nullable=False, default=10, server_default="10")
    commission_basis = Column(String(10), nullable=False, default="profit", server_default="profit")
    # Operaciones con partidas sin costo no confirmadas: warn (se suman con aviso) | exclude (no se suman).
    missing_cost_policy = Column(String(10), nullable=False, default="warn", server_default="warn")
