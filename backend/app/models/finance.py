from sqlalchemy import Column, Date, ForeignKey, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.models.base import BaseModel, TenantMixin


class OperationExpense(BaseModel, TenantMixin):
    """Gasto de una operación (cotización aceptada) que reduce su utilidad:
    flete, instalación, viáticos, honorarios, etc."""

    __tablename__ = "operation_expenses"

    quote_id = Column(UUID(as_uuid=True), ForeignKey("quotes.id", ondelete="CASCADE"), nullable=False, index=True)
    expense_date = Column(Date, nullable=False, index=True)
    # freight | installation | travel | fees | other
    category = Column(String(20), nullable=False, default="other", server_default="other")
    description = Column(String(200), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    currency = Column(String(3), nullable=False, default="MXN", server_default="MXN")
    reference = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)

    quote = relationship("Quote", lazy="joined")


class CommissionPayment(BaseModel, TenantMixin):
    """Liquidación de la comisión de un vendedor por una operación.

    Congela la base, el porcentaje y el monto al momento de pagarla, para que
    cambios posteriores (gastos, porcentaje) no alteren lo ya pagado. Si se
    registró por error se anula con un motivo.
    """

    __tablename__ = "commission_payments"

    quote_id = Column(UUID(as_uuid=True), ForeignKey("quotes.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    basis = Column(String(10), nullable=False)  # profit | sales
    base_amount = Column(Numeric(14, 2), nullable=False)
    rate = Column(Numeric(5, 2), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    currency = Column(String(3), nullable=False, default="MXN", server_default="MXN")
    paid_date = Column(Date, nullable=False, index=True)
    reference = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="applied", server_default="applied", index=True)
    void_reason = Column(String(300), nullable=True)

    quote = relationship("Quote", lazy="joined")
    user = relationship("User", lazy="joined")
