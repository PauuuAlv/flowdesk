from sqlalchemy import Column, Date, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.models.base import BaseModel, TenantMixin


class ClientPayment(BaseModel, TenantMixin):
    """Cobro recibido de un cliente por una cotización aceptada (venta).

    Igual que los pagos a proveedores: no se borra, se anula con motivo, y
    solo los cobros "applied" cuentan para el saldo de la venta.
    """

    __tablename__ = "client_payments"

    quote_id = Column(UUID(as_uuid=True), ForeignKey("quotes.id", ondelete="CASCADE"), nullable=False, index=True)
    client_id = Column(UUID(as_uuid=True), ForeignKey("clients.id"), nullable=False, index=True)
    payment_date = Column(Date, nullable=False, index=True)
    amount = Column(Numeric(14, 2), nullable=False)
    # Siempre la moneda de la cotización.
    currency = Column(String(3), nullable=False, default="MXN", server_default="MXN")
    # transfer | cash | check | card | other
    method = Column(String(20), nullable=False, default="transfer", server_default="transfer")
    reference = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="applied", server_default="applied", index=True)
    void_reason = Column(String(300), nullable=True)
    receipt_path = Column(String(255), nullable=True)
    receipt_filename = Column(String(255), nullable=True)
    receipt_content_type = Column(String(120), nullable=True)
    receipt_size = Column(Integer, nullable=True)

    quote = relationship("Quote", lazy="joined")
    client = relationship("Client", lazy="joined")
