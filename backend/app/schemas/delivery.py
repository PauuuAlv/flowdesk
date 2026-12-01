from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

DeliveryStatus = Literal["scheduled", "in_transit", "delivered", "cancelled"]
EvidenceKind = Literal["photo", "signature", "document", "other"]


def _clean(value: str | None) -> str | None:
    value = " ".join(value.split()) if value else None
    return value or None


class DeliveryItemRequest(BaseModel):
    quote_item_id: str
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class DeliveryHeader(BaseModel):
    scheduled_date: date
    owner_user_id: str | None = None
    address: str | None = Field(default=None, max_length=1000)
    contact_name: str | None = Field(default=None, max_length=140)
    contact_phone: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("contact_name", "contact_phone")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        return _clean(value)

    @field_validator("address", "notes")
    @classmethod
    def strip_multiline(cls, value: str | None) -> str | None:
        value = value.strip() if value else None
        return value or None


class CreateDeliveryRequest(DeliveryHeader):
    quote_id: str
    items: list[DeliveryItemRequest] = Field(min_length=1, max_length=200)


class UpdateDeliveryRequest(DeliveryHeader):
    pass


class DeliveryStatusRequest(BaseModel):
    status: Literal["scheduled", "in_transit", "cancelled"]
    reason: str | None = Field(default=None, max_length=300)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        return _clean(value)


class DeliverRequest(BaseModel):
    received_by: str = Field(min_length=2, max_length=140)
    delivered_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("received_by")
    @classmethod
    def normalize_receiver(cls, value: str) -> str:
        return " ".join(value.split())


class DeliveryItemResponse(BaseModel):
    id: str
    quote_item_id: str
    product_id: str | None
    description: str
    quantity: Decimal
    tracks_stock: bool
    stock_available: Decimal | None
    allows_fractions: bool


class EvidenceResponse(BaseModel):
    id: str
    kind: EvidenceKind
    filename: str
    content_type: str
    size: int
    notes: str | None
    created_at: datetime


class DeliveryResponse(BaseModel):
    id: str
    folio: str
    quote_id: str
    quote_folio: str
    client_id: str
    client_name: str
    owner_user_id: str
    owner_name: str
    scheduled_date: date
    address: str | None
    contact_name: str | None
    contact_phone: str | None
    status: DeliveryStatus
    delivered_at: datetime | None
    received_by: str | None
    notes: str | None
    cancel_reason: str | None
    items: list[DeliveryItemResponse]
    evidences: list[EvidenceResponse]
    created_at: datetime


class DeliverySummary(BaseModel):
    id: str
    folio: str
    quote_id: str
    quote_folio: str
    client_id: str
    client_name: str
    owner_name: str
    scheduled_date: date
    status: DeliveryStatus
    delivered_at: datetime | None
    received_by: str | None
    items_count: int
    evidences_count: int


class PendingQuoteItem(BaseModel):
    quote_item_id: str
    product_id: str | None
    description: str
    quantity: Decimal
    delivered: Decimal
    scheduled: Decimal
    pending: Decimal
    tracks_stock: bool
    stock_available: Decimal | None
    allows_fractions: bool


class PendingQuote(BaseModel):
    quote_id: str
    quote_folio: str
    client_id: str
    client_name: str
    client_contact: str | None
    client_phone: str | None
    owner_user_id: str
    owner_name: str
    issue_date: date
    items: list[PendingQuoteItem]
    fully_scheduled: bool
    fully_delivered: bool
