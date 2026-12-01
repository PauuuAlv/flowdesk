from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.currencies import CurrencyCode

PurchaseOrderStatus = Literal["draft", "sent", "partial", "received", "cancelled"]
MONEY = Decimal("0.01")


def _clean_optional(value: str | None) -> str | None:
    value = value.strip() if value else None
    return value or None


class PurchaseOrderItemRequest(BaseModel):
    product_id: str | None = None
    quote_item_id: str | None = None
    description: str = Field(min_length=2, max_length=240)
    supplier_sku: str | None = Field(default=None, max_length=60)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    unit_cost: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    tax_rate: Decimal = Field(default=Decimal("16"), ge=0, le=100, max_digits=5, decimal_places=2)

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("supplier_sku")
    @classmethod
    def normalize_sku(cls, value: str | None) -> str | None:
        return _clean_optional(value)


class SavePurchaseOrderRequest(BaseModel):
    supplier_id: str
    quote_id: str | None = None
    issue_date: date
    expected_date: date | None = None
    # Sin moneda: al crear se usa la del proveedor; al editar se conserva la actual.
    currency: CurrencyCode | None = None
    notes: str | None = Field(default=None, max_length=1000)
    items: list[PurchaseOrderItemRequest] = Field(min_length=1, max_length=100)

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, value: str | None) -> str | None:
        return _clean_optional(value)

    @model_validator(mode="after")
    def validate_dates(self):
        if self.expected_date and self.expected_date < self.issue_date:
            raise ValueError("expected_date must not be before issue_date")
        return self


class UpdatePurchaseOrderStatusRequest(BaseModel):
    status: Literal["sent", "cancelled"]


class ReceiveItemRequest(BaseModel):
    item_id: str
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class ReceivePurchaseOrderRequest(BaseModel):
    items: list[ReceiveItemRequest] = Field(min_length=1, max_length=100)


class PurchaseOrderItemResponse(BaseModel):
    id: str
    product_id: str | None
    product_sku: str | None
    quote_item_id: str | None
    position: int
    description: str
    supplier_sku: str | None
    quantity: Decimal
    unit_cost: Decimal
    tax_rate: Decimal
    amount: Decimal
    received_quantity: Decimal
    # Si la cantidad puede llevar decimales (según la unidad del producto).
    allows_fractions: bool
    pending_quantity: Decimal


class PurchaseOrderResponse(BaseModel):
    id: str
    folio: str
    supplier_id: str
    supplier_name: str
    supplier_email: str | None
    supplier_contact: str | None
    quote_id: str | None
    quote_folio: str | None
    client_name: str | None
    owner_user_id: str
    owner_name: str
    issue_date: date
    expected_date: date | None
    currency: str
    payment_terms: str
    credit_days: int
    subtotal: Decimal
    tax: Decimal
    total: Decimal
    status: PurchaseOrderStatus
    notes: str | None
    items: list[PurchaseOrderItemResponse]
    # Cuentas por pagar (ver app/services/payables.py).
    due_date: date
    paid_amount: Decimal
    balance: Decimal
    payment_status: Literal["not_payable", "unpaid", "partial", "paid"]
    days_overdue: int
    created_at: datetime
    updated_at: datetime


class GenerateFromQuoteResponse(BaseModel):
    """Resultado de generar órdenes desde una cotización aceptada."""

    orders: list[PurchaseOrderResponse]
    # Partidas que no se pudieron asignar (sin producto o sin proveedor ligado).
    unassigned: list[str]


def line_amount(quantity: Decimal, unit_cost: Decimal) -> Decimal:
    return (quantity * unit_cost).quantize(MONEY, ROUND_HALF_UP)


def calculate_totals(items: list[PurchaseOrderItemRequest]) -> tuple[Decimal, Decimal, Decimal]:
    """Subtotal, IVA y total. El IVA se calcula por partida (cada una con su tasa)."""
    subtotal = sum((line_amount(x.quantity, x.unit_cost) for x in items), Decimal("0"))
    tax = sum(
        (line_amount(x.quantity, x.unit_cost) * x.tax_rate / Decimal("100") for x in items),
        Decimal("0"),
    ).quantize(MONEY, ROUND_HALF_UP)
    subtotal = subtotal.quantize(MONEY, ROUND_HALF_UP)
    return subtotal, tax, (subtotal + tax).quantize(MONEY, ROUND_HALF_UP)


class SendPurchaseOrderEmailRequest(BaseModel):
    """Mensaje opcional que se agrega al correo para el proveedor."""

    message: str | None = Field(default=None, max_length=2000)
