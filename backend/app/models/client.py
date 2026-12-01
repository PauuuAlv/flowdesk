from sqlalchemy import Column, Integer, String, Text, UniqueConstraint

from app.models.base import BaseModel, TenantMixin


class Client(BaseModel, TenantMixin):
    __tablename__ = "clients"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_client_tenant_email"),
    )

    company_name = Column(String(120), nullable=False, index=True)
    contact_name = Column(String(120), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    phone = Column(String(30), nullable=True)
    # RFC u otro identificador fiscal (RF-015: se puede buscar por él).
    tax_id = Column(String(20), nullable=True, index=True)
    status = Column(String(20), nullable=False, default="active", index=True)
    # Condiciones de pago del cliente: cash (al entregar) | credit | advance.
    payment_terms = Column(String(20), nullable=False, default="cash", server_default="cash")
    credit_days = Column(Integer, nullable=False, default=0, server_default="0")
    notes = Column(Text, nullable=True)
