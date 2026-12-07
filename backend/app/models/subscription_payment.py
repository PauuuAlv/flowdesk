from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID

from app.models.base import BaseModel, TenantMixin


class SubscriptionPayment(BaseModel, TenantMixin):
    """Intento de cobro de la suscripción SaaS; no se mezcla con cobros CRM."""

    __tablename__ = "subscription_payments"

    plan_key = Column(String(30), nullable=False)
    billing_cycle = Column(String(20), nullable=False)
    amount_mxn = Column(Integer, nullable=False)  # centavos
    status = Column(String(20), nullable=False, index=True)
    provider = Column(String(30), nullable=False, default="simulation")
    provider_reference = Column(String(120), nullable=True, unique=True)
    paid_at = Column(DateTime(timezone=True), nullable=True)
    failure_reason = Column(String(255), nullable=True)
