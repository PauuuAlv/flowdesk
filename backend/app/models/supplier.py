from sqlalchemy import Column, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.models.base import BaseModel, TenantMixin


class Supplier(BaseModel, TenantMixin):
    """Proveedor de la empresa: a quién se le compra lo que se vende.

    Guarda los datos comerciales de compra (condiciones de pago, días de
    crédito y tiempo de entrega habitual) que después usan las órdenes de
    compra y el cálculo de utilidad.
    """

    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tax_id", name="uq_supplier_tenant_tax_id"),
    )

    company_name = Column(String(120), nullable=False, index=True)
    # RFC u otro identificador fiscal; opcional, pero único dentro de la empresa.
    tax_id = Column(String(20), nullable=True, index=True)
    contact_name = Column(String(120), nullable=True)
    email = Column(String(255), nullable=True, index=True)
    phone = Column(String(30), nullable=True)
    website = Column(String(255), nullable=True)
    address = Column(Text, nullable=True)
    # Condiciones comerciales generales del proveedor.
    payment_terms = Column(String(20), nullable=False, default="cash", server_default="cash")
    credit_days = Column(Integer, nullable=False, default=0, server_default="0")
    lead_time_days = Column(Integer, nullable=True)
    currency = Column(String(3), nullable=False, default="MXN", server_default="MXN")
    status = Column(String(20), nullable=False, default="active", index=True)
    notes = Column(Text, nullable=True)

    products = relationship(
        "SupplierProduct",
        back_populates="supplier",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class SupplierProduct(BaseModel, TenantMixin):
    """Precio de compra de un producto del catálogo con un proveedor."""

    __tablename__ = "supplier_products"
    __table_args__ = (
        UniqueConstraint("supplier_id", "product_id", name="uq_supplier_product"),
    )

    supplier_id = Column(
        UUID(as_uuid=True), ForeignKey("suppliers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id = Column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True)
    # Clave con la que el proveedor identifica el artículo (su propio SKU).
    supplier_sku = Column(String(60), nullable=True)
    cost = Column(Numeric(14, 2), nullable=False)
    currency = Column(String(3), nullable=False, default="MXN", server_default="MXN")
    # Si es nulo se usa el tiempo de entrega general del proveedor.
    lead_time_days = Column(Integer, nullable=True)
    min_order_quantity = Column(Numeric(14, 2), nullable=True)
    notes = Column(Text, nullable=True)

    supplier = relationship("Supplier", back_populates="products")
    product = relationship("Product", lazy="joined")
