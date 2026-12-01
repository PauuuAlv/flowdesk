from sqlalchemy import Column, Date, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.models.base import BaseModel, TenantMixin


class SupplierPayment(BaseModel, TenantMixin):
    """Pago a un proveedor aplicado a una orden de compra.

    Un pago no se borra: si se registró por error se anula (status "voided")
    con un motivo, para conservar la trazabilidad. Solo los pagos "applied"
    cuentan para el saldo de la orden.
    """

    __tablename__ = "supplier_payments"

    purchase_order_id = Column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Copia del proveedor de la orden, para consultar pagos por proveedor.
    supplier_id = Column(UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=False, index=True)
    payment_date = Column(Date, nullable=False, index=True)
    amount = Column(Numeric(14, 2), nullable=False)
    # Siempre la moneda de la orden (no se mezclan monedas en un saldo).
    currency = Column(String(3), nullable=False, default="MXN", server_default="MXN")
    # transfer | cash | check | card | other
    method = Column(String(20), nullable=False, default="transfer", server_default="transfer")
    # Referencia bancaria: folio de transferencia, número de cheque, autorización…
    reference = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="applied", server_default="applied", index=True)
    void_reason = Column(String(300), nullable=True)
    # Comprobante (PDF o imagen) en MEDIA_ROOT; receipt_path es relativo a esa carpeta.
    receipt_path = Column(String(255), nullable=True)
    receipt_filename = Column(String(255), nullable=True)
    receipt_content_type = Column(String(100), nullable=True)
    receipt_size = Column(Integer, nullable=True)

    purchase_order = relationship("PurchaseOrder", back_populates="payments")
    supplier = relationship("Supplier", lazy="joined")
