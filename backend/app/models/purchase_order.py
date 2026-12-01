from sqlalchemy import Column, Date, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.models.base import BaseModel, TenantMixin


class PurchaseOrder(BaseModel, TenantMixin):
    """Orden de compra a un proveedor.

    Puede nacer de una cotización aceptada (quote_id) o hacerse suelta (por
    ejemplo, para reponer existencias). Guarda una copia de las condiciones de
    pago del proveedor al momento de crearla, porque el proveedor puede
    cambiarlas después y la orden debe conservar lo pactado.

    Estados: draft → sent → partial → received; draft/sent → cancelled.
    """

    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sequence", name="uq_purchase_order_tenant_sequence"),
    )

    sequence = Column(Integer, nullable=False)
    prefix = Column(String(12), nullable=False, default="OC", server_default="OC")
    supplier_id = Column(UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=False, index=True)
    quote_id = Column(UUID(as_uuid=True), ForeignKey("quotes.id"), nullable=True, index=True)
    owner_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    issue_date = Column(Date, nullable=False)
    expected_date = Column(Date, nullable=True, index=True)
    currency = Column(String(3), nullable=False, default="MXN", server_default="MXN")
    payment_terms = Column(String(20), nullable=False, default="cash", server_default="cash")
    credit_days = Column(Integer, nullable=False, default=0, server_default="0")
    subtotal = Column(Numeric(14, 2), nullable=False, default=0)
    tax = Column(Numeric(14, 2), nullable=False, default=0)
    total = Column(Numeric(14, 2), nullable=False, default=0)
    status = Column(String(20), nullable=False, default="draft", server_default="draft", index=True)
    notes = Column(Text, nullable=True)

    supplier = relationship("Supplier", lazy="joined")
    quote = relationship("Quote", lazy="joined")
    owner = relationship("User", lazy="joined")
    payments = relationship(
        "SupplierPayment",
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="SupplierPayment.payment_date",
    )
    items = relationship(
        "PurchaseOrderItem",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="PurchaseOrderItem.position",
    )


class PurchaseOrderItem(BaseModel):
    __tablename__ = "purchase_order_items"

    purchase_order_id = Column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id = Column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=True, index=True)
    # Partida de la cotización que esta compra surte (para calcular la utilidad).
    quote_item_id = Column(
        UUID(as_uuid=True), ForeignKey("quote_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    position = Column(Integer, nullable=False)
    description = Column(String(240), nullable=False)
    supplier_sku = Column(String(60), nullable=True)
    quantity = Column(Numeric(12, 2), nullable=False)
    unit_cost = Column(Numeric(14, 2), nullable=False)
    tax_rate = Column(Numeric(5, 2), nullable=False, default=16)
    amount = Column(Numeric(14, 2), nullable=False)
    received_quantity = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")

    product = relationship("Product", lazy="joined")
