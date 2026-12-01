from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

PaymentMethod = Literal["transfer", "cash", "check", "card", "other"]
PaymentStatus = Literal["applied", "voided"]


def _clean(value: str | None) -> str | None:
    value = " ".join(value.split()) if value else None
    return value or None


class CreateSupplierPaymentRequest(BaseModel):
    payment_date: date
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    method: PaymentMethod = "transfer"
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("reference", "notes")
    @classmethod
    def normalize(cls, value: str | None) -> str | None:
        return _clean(value)


class VoidSupplierPaymentRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=300)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        return " ".join(value.split())


class SupplierPaymentResponse(BaseModel):
    id: str
    purchase_order_id: str
    purchase_order_folio: str
    supplier_id: str
    supplier_name: str
    payment_date: date
    amount: Decimal
    currency: str
    method: PaymentMethod
    reference: str | None
    notes: str | None
    status: PaymentStatus
    void_reason: str | None
    receipt_filename: str | None = None
    receipt_content_type: str | None = None
    receipt_size: int | None = None
    created_at: datetime


class PayableOrder(BaseModel):
    """Orden con saldo pendiente (una fila de cuentas por pagar)."""

    id: str
    folio: str
    supplier_id: str
    supplier_name: str
    status: str
    issue_date: date
    due_date: date
    days_overdue: int
    days_to_due: int
    payment_terms: str
    credit_days: int
    currency: str
    total: Decimal
    paid_amount: Decimal
    balance: Decimal
    payment_status: str


class PayablesSummary(BaseModel):
    """Totales por moneda (no se suman monedas distintas)."""

    currency: str
    pending: Decimal
    overdue: Decimal
    due_next_7_days: Decimal
    orders: int


class PayablesResponse(BaseModel):
    today: date
    summary: list[PayablesSummary]
    orders: list[PayableOrder]
