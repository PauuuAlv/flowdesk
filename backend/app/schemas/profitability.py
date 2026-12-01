from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.core.currencies import CurrencyCode

ExpenseCategory = Literal["freight", "installation", "travel", "fees", "other"]
CommissionBasis = Literal["profit", "sales"]
# Operaciones con partidas sin costo sin confirmar: se suman con aviso o no se suman a la utilidad.
MissingCostPolicy = Literal["warn", "exclude"]


def _clean(value: str | None) -> str | None:
    value = " ".join(value.split()) if value else None
    return value or None


class CreateExpenseRequest(BaseModel):
    expense_date: date
    category: ExpenseCategory = "other"
    description: str = Field(min_length=2, max_length=200)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: CurrencyCode | None = None
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("description", "reference", "notes")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        return _clean(value)


class PayCommissionRequest(BaseModel):
    paid_date: date
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("reference", "notes")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        return _clean(value)


class VoidCommissionRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=300)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        return " ".join(value.split())


class UserCommissionRate(BaseModel):
    user_id: str
    commission_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)


class CommissionSettingsRequest(BaseModel):
    commission_rate: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    commission_basis: CommissionBasis
    missing_cost_policy: MissingCostPolicy | None = None
    users: list[UserCommissionRate] = Field(default_factory=list, max_length=500)


class CostReviewItem(BaseModel):
    quote_item_id: str
    # Costo unitario de la partida; vacío = quitar el costo capturado.
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=4)


class CostReviewRequest(BaseModel):
    """Revisión de utilidad: capturar costos de partidas sin costo y/o confirmar la utilidad."""
    costs: list[CostReviewItem] = Field(default_factory=list, max_length=500)
    # True: la utilidad es la correcta así; False: quitar la confirmación; None: no cambiar.
    confirmed: bool | None = None


class SellerRate(BaseModel):
    user_id: str
    name: str
    email: str
    role: str | None
    commission_rate: Decimal | None


class CommissionSettingsResponse(BaseModel):
    commission_rate: Decimal
    commission_basis: CommissionBasis
    missing_cost_policy: MissingCostPolicy = "warn"
    users: list[SellerRate]


class ExpenseResponse(BaseModel):
    id: str
    expense_date: date
    category: ExpenseCategory
    description: str
    amount: Decimal
    currency: str
    reference: str | None
    notes: str | None
    created_at: datetime


class CommissionPaymentResponse(BaseModel):
    id: str
    quote_id: str
    quote_folio: str
    client_name: str
    user_id: str
    user_name: str
    basis: CommissionBasis
    base_amount: Decimal
    rate: Decimal
    amount: Decimal
    currency: str
    paid_date: date
    reference: str | None
    notes: str | None
    status: str
    void_reason: str | None
    created_at: datetime


class CostLineResponse(BaseModel):
    quote_item_id: str | None
    description: str
    quantity: Decimal
    sale_amount: Decimal
    cost_amount: Decimal
    profit: Decimal
    source: str
    missing_quantity: Decimal
    cost_override: Decimal | None = None


class OperationOrder(BaseModel):
    id: str
    folio: str
    supplier_name: str
    status: str
    currency: str
    subtotal: Decimal
    total: Decimal


class OperationSummary(BaseModel):
    quote_id: str
    quote_folio: str
    client_id: str
    client_name: str
    owner_user_id: str
    owner_name: str
    issue_date: date
    currency: str
    revenue: Decimal
    purchase_cost: Decimal
    expenses: Decimal
    profit: Decimal
    margin: Decimal | None
    has_missing_cost: bool
    # Tiene partidas sin costo y nadie ha confirmado que la utilidad sea la correcta.
    needs_cost_review: bool = False
    profit_confirmed: bool = False
    # Venta de lo que no tiene costo (lo que podría estar inflando la utilidad).
    missing_sale_amount: Decimal = Decimal("0")
    commission_rate: Decimal
    commission_basis: CommissionBasis
    commission_amount: Decimal
    commission_status: Literal["paid", "pending", "awaiting_collection", "none"]
    total_with_tax: Decimal
    collected: Decimal
    collected_net: Decimal
    balance: Decimal
    collection_status: Literal["unpaid", "partial", "paid"]
    realized_profit: Decimal


class OperationDetail(OperationSummary):
    commission_base: Decimal
    lines: list[CostLineResponse]
    orders: list[OperationOrder]
    expense_items: list[ExpenseResponse]
    commission_payment: CommissionPaymentResponse | None
    warnings: list[str]
    profit_confirmed_at: datetime | None = None
    profit_confirmed_by_name: str | None = None


class CurrencyTotals(BaseModel):
    currency: str
    revenue: Decimal
    purchase_cost: Decimal
    expenses: Decimal
    profit: Decimal
    margin: Decimal | None
    commission_pending: Decimal
    commission_paid: Decimal
    commission_awaiting: Decimal = Decimal("0")
    collected: Decimal = Decimal("0")
    collected_net: Decimal = Decimal("0")
    receivable: Decimal = Decimal("0")
    realized_profit: Decimal = Decimal("0")
    operations: int
    # Operaciones con partidas sin costo por revisar (y, con la política "exclude", fuera de la suma).
    pending_review: int = 0
    excluded: int = 0


class OperationsResponse(BaseModel):
    missing_cost_policy: MissingCostPolicy = "warn"
    totals: list[CurrencyTotals]
    operations: list[OperationSummary]
