from sqlalchemy import Column, Date, ForeignKey, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.models.base import BaseModel, TenantMixin


class InventoryMovement(BaseModel, TenantMixin):
    """Entrada, salida o ajuste de existencias de un producto.

    Las existencias de cada producto (`products.stock_quantity`) son siempre la
    suma de sus movimientos; el movimiento guarda además el saldo resultante
    para mostrar el historial tipo kárdex sin recalcularlo.

    - movement_type: in | out | adjustment
    - source: purchase_receipt (recepción de orden de compra), delivery
      (entrega a cliente), delivery_cancel (entrega revertida), manual
      (entrada o salida capturada) o count (ajuste por conteo físico).
    """

    __tablename__ = "inventory_movements"

    product_id = Column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True)
    movement_type = Column(String(20), nullable=False, index=True)
    source = Column(String(30), nullable=False, index=True)
    # Con signo: positivo entra, negativo sale.
    quantity = Column(Numeric(14, 2), nullable=False)
    balance_after = Column(Numeric(14, 2), nullable=False)
    unit_cost = Column(Numeric(14, 2), nullable=True)
    currency = Column(String(3), nullable=True)
    movement_date = Column(Date, nullable=False, index=True)
    purchase_order_id = Column(UUID(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=True, index=True)
    delivery_id = Column(UUID(as_uuid=True), ForeignKey("deliveries.id"), nullable=True, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    reference = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)

    product = relationship("Product", lazy="joined")
    user = relationship("User", lazy="joined")
