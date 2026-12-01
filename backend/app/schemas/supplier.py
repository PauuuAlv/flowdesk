from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.core.currencies import CurrencyCode

SupplierStatus = Literal["active", "inactive"]
# cash = contado, credit = crédito (con días), advance = anticipo antes de surtir.
PaymentTerms = Literal["cash", "credit", "advance"]


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


class SupplierPayload(BaseModel):
    company_name: str = Field(min_length=2, max_length=120)
    tax_id: str | None = Field(default=None, max_length=20)
    contact_name: str | None = Field(default=None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=30)
    website: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    payment_terms: PaymentTerms = "cash"
    credit_days: int = Field(default=0, ge=0, le=365)
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    # Sin indicarla: al crear, la de la empresa; al editar, la actual.
    currency: CurrencyCode | None = None
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("company_name")
    @classmethod
    def normalize_company_name(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("contact_name")
    @classmethod
    def normalize_contact_name(cls, value: str | None) -> str | None:
        normalized = " ".join(value.split()) if value else None
        return normalized or None

    @field_validator("tax_id", mode="before")
    @classmethod
    def normalize_tax_id(cls, value: str | None) -> str | None:
        if not value or not str(value).strip():
            return None
        return "".join(str(value).split()).upper()

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if value is None or not str(value).strip():
            return None
        return str(value).strip().lower()

    @field_validator("phone", "website", "address", "notes")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        return _clean_optional(value)

    @model_validator(mode="after")
    def credit_days_only_with_credit(self):
        if self.payment_terms == "credit" and self.credit_days == 0:
            raise ValueError("Credit payment terms require credit days")
        if self.payment_terms != "credit":
            self.credit_days = 0
        return self


class CreateSupplierRequest(SupplierPayload):
    pass


class UpdateSupplierRequest(SupplierPayload):
    status: SupplierStatus


class UpdateSupplierStatusRequest(BaseModel):
    status: SupplierStatus


class SupplierProductPayload(BaseModel):
    product_id: str
    supplier_sku: str | None = Field(default=None, max_length=60)
    cost: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    currency: CurrencyCode | None = None
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    min_order_quantity: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("supplier_sku", "notes")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        return _clean_optional(value)


class SupplierProductResponse(BaseModel):
    id: str
    supplier_id: str
    supplier_name: str
    supplier_status: str
    product_id: str
    product_name: str
    product_sku: str
    product_status: str
    product_allows_fractions: bool
    supplier_sku: str | None
    cost: Decimal
    currency: str
    lead_time_days: int | None
    effective_lead_time_days: int | None
    min_order_quantity: Decimal | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class SupplierResponse(BaseModel):
    id: str
    company_name: str
    tax_id: str | None
    contact_name: str | None
    email: str | None
    phone: str | None
    website: str | None
    address: str | None
    payment_terms: PaymentTerms
    credit_days: int
    lead_time_days: int | None
    currency: str
    status: SupplierStatus
    notes: str | None
    product_count: int
    created_at: datetime
    updated_at: datetime
