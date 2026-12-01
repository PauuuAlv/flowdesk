from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.models.base import BaseModel, TenantMixin


class Delivery(BaseModel, TenantMixin):
    """Entrega al cliente de lo vendido en una cotización aceptada.

    Estados: scheduled (programada) → in_transit (en camino) → delivered
    (entregada, con quién recibió). Puede cancelarse mientras no se entregue.
    Al entregarse, los productos salen del inventario.
    """

    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("tenant_id", "sequence", name="uq_delivery_tenant_sequence"),)

    sequence = Column(Integer, nullable=False)
    prefix = Column(String(12), nullable=False, default="ENT", server_default="ENT")
    quote_id = Column(UUID(as_uuid=True), ForeignKey("quotes.id"), nullable=False, index=True)
    client_id = Column(UUID(as_uuid=True), ForeignKey("clients.id"), nullable=False, index=True)
    owner_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    scheduled_date = Column(Date, nullable=False, index=True)
    address = Column(Text, nullable=True)
    contact_name = Column(String(140), nullable=True)
    contact_phone = Column(String(40), nullable=True)
    status = Column(String(20), nullable=False, default="scheduled", server_default="scheduled", index=True)
    delivered_at = Column(DateTime(timezone=True), nullable=True)
    received_by = Column(String(140), nullable=True)
    notes = Column(Text, nullable=True)
    cancel_reason = Column(String(300), nullable=True)

    quote = relationship("Quote", lazy="joined")
    client = relationship("Client", lazy="joined")
    owner = relationship("User", lazy="joined")
    items = relationship(
        "DeliveryItem", cascade="all, delete-orphan", lazy="selectin", order_by="DeliveryItem.position"
    )
    evidences = relationship(
        "DeliveryEvidence", cascade="all, delete-orphan", lazy="selectin", order_by="DeliveryEvidence.created_at"
    )


class DeliveryItem(BaseModel):
    __tablename__ = "delivery_items"

    delivery_id = Column(UUID(as_uuid=True), ForeignKey("deliveries.id", ondelete="CASCADE"), nullable=False, index=True)
    quote_item_id = Column(UUID(as_uuid=True), ForeignKey("quote_items.id"), nullable=False, index=True)
    product_id = Column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=True, index=True)
    position = Column(Integer, nullable=False)
    description = Column(String(240), nullable=False)
    quantity = Column(Numeric(12, 2), nullable=False)

    product = relationship("Product", lazy="joined")


class DeliveryEvidence(BaseModel, TenantMixin):
    """Evidencia de una entrega: foto, firma de recibido o documento."""

    __tablename__ = "delivery_evidences"

    delivery_id = Column(UUID(as_uuid=True), ForeignKey("deliveries.id", ondelete="CASCADE"), nullable=False, index=True)
    # photo | signature | document | other
    kind = Column(String(20), nullable=False, default="photo", server_default="photo")
    file_path = Column(String(255), nullable=False)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=False)
    size = Column(Integer, nullable=False)
    notes = Column(String(300), nullable=True)
