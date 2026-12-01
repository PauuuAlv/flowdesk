"""Esquemas de leads, contratos, renovaciones, tickets y documentos."""
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.core.currencies import CurrencyCode

# Se deriva de la etapa del pipeline de prospectos: normal → open, won → converted, lost → discarded.
LeadStatus = Literal["open", "discarded", "converted"]
LeadSource = Literal["web", "referral", "phone", "event", "social", "other"]
ContractStatus = Literal["active", "cancelled", "renewed"]
BillingFrequency = Literal["one_time", "monthly", "quarterly", "annual"]
TicketStatus = Literal["open", "in_progress", "resolved", "closed"]
TicketPriority = Literal["low", "normal", "high", "urgent"]
TicketCategory = Literal["support", "incident", "request", "warranty", "other"]
DocumentEntity = Literal["client", "lead", "opportunity", "contract", "ticket"]


def clean(value: str | None) -> str | None:
    value = " ".join(value.split()) if value else None
    return value or None


def clean_block(value: str | None) -> str | None:
    value = value.strip() if value else None
    return value or None


# --- Leads -------------------------------------------------------------------

class LeadPayload(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    company_name: str | None = Field(default=None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=30)
    job_title: str | None = Field(default=None, max_length=120)
    source: LeadSource = "other"
    owner_user_id: str | None = None
    estimated_amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: CurrencyCode | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("full_name", "company_name", "phone", "job_title")
    @classmethod
    def normalize(cls, value: str | None) -> str | None:
        return clean(value)

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, value: str | None) -> str | None:
        return clean_block(value)

    @field_validator("email", mode="before")
    @classmethod
    def empty_email(cls, value):
        return value.strip().lower() if isinstance(value, str) and value.strip() else None


class LeadStageRequest(BaseModel):
    """Mover el prospecto a una etapa abierta del pipeline de prospectos."""
    stage_id: str


class LeadStageResponse(BaseModel):
    id: str
    key: str
    name: str
    stage_type: Literal["normal", "won", "lost"]
    position: int
    color: str


class LeadPipelineResponse(BaseModel):
    id: str
    name: str
    description: str | None
    color: str
    stages: list[LeadStageResponse]


class LeadStatusRequest(BaseModel):
    """Descartar (con motivo) o reactivar un prospecto descartado (vuelve a la primera etapa)."""
    status: Literal["open", "discarded"]
    reason: str | None = Field(default=None, max_length=300)

    @field_validator("reason")
    @classmethod
    def normalize(cls, value: str | None) -> str | None:
        return clean(value)


class ConvertLeadRequest(BaseModel):
    """Convierte el lead: usa un cliente existente o crea uno nuevo, y
    opcionalmente crea la oportunidad en la primera etapa del pipeline."""

    client_id: str | None = None
    company_name: str | None = Field(default=None, max_length=120)
    contact_name: str | None = Field(default=None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=30)
    tax_id: str | None = Field(default=None, max_length=20)
    # El pipeline de prospectos termina en el cliente; la oportunidad es opcional.
    create_opportunity: bool = False
    opportunity_name: str | None = Field(default=None, max_length=140)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: CurrencyCode | None = None
    pipeline_id: str | None = None
    expected_close_date: date | None = None

    @field_validator("company_name", "contact_name", "phone", "opportunity_name")
    @classmethod
    def normalize(cls, value: str | None) -> str | None:
        return clean(value)

    @field_validator("tax_id")
    @classmethod
    def normalize_tax(cls, value: str | None) -> str | None:
        return "".join(value.split()).upper() if value and value.strip() else None

    @model_validator(mode="after")
    def check(self):
        if not self.client_id and not (self.company_name and self.contact_name and self.email):
            raise ValueError("company_name, contact_name and email are required to create the client")
        if self.create_opportunity and not self.opportunity_name:
            raise ValueError("opportunity_name is required")
        return self


class LeadResponse(BaseModel):
    id: str
    full_name: str
    company_name: str | None
    email: str | None
    phone: str | None
    job_title: str | None
    source: LeadSource
    status: LeadStatus
    stage_id: str | None = None
    stage_name: str | None = None
    stage_color: str | None = None
    stage_type: str | None = None
    owner_user_id: str
    owner_name: str
    estimated_amount: Decimal | None
    currency: str
    notes: str | None
    discard_reason: str | None
    converted_at: datetime | None
    converted_client_id: str | None
    converted_opportunity_id: str | None
    # Seguimiento en el pipeline de prospectos.
    pending_activities: int = 0
    next_activity_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


# --- Contratos y renovaciones ------------------------------------------------

class ContractPayload(BaseModel):
    client_id: str
    quote_id: str | None = None
    owner_user_id: str | None = None
    title: str = Field(min_length=2, max_length=160)
    start_date: date
    end_date: date
    amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    currency: CurrencyCode | None = None
    billing_frequency: BillingFrequency = "one_time"
    renewal_notice_days: int = Field(default=30, ge=0, le=365)
    auto_renew: bool = False
    terms: str | None = Field(default=None, max_length=10000)

    @field_validator("title")
    @classmethod
    def normalize(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("terms")
    @classmethod
    def normalize_terms(cls, value: str | None) -> str | None:
        return clean_block(value)

    @model_validator(mode="after")
    def check_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class CancelRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=300)

    @field_validator("reason")
    @classmethod
    def normalize(cls, value: str) -> str:
        return " ".join(value.split())


class StartRenewalRequest(BaseModel):
    owner_user_id: str | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CompleteRenewalRequest(BaseModel):
    start_date: date
    end_date: date
    amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    title: str | None = Field(default=None, max_length=160)
    terms: str | None = Field(default=None, max_length=10000)
    notes: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def check_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class ContractResponse(BaseModel):
    id: str
    folio: str
    client_id: str
    client_name: str
    quote_id: str | None
    quote_folio: str | None
    owner_user_id: str
    owner_name: str
    title: str
    start_date: date
    end_date: date
    amount: Decimal
    currency: str
    billing_frequency: BillingFrequency
    renewal_notice_days: int
    auto_renew: bool
    terms: str | None
    status: ContractStatus
    effective_status: Literal["active", "expiring", "expired", "cancelled", "renewed"]
    days_to_end: int
    cancel_reason: str | None
    renewed_from_id: str | None
    renewed_by_id: str | None
    open_renewal_id: str | None
    created_at: datetime


class RenewalResponse(BaseModel):
    id: str | None
    contract_id: str
    contract_folio: str
    contract_title: str
    client_id: str
    client_name: str
    end_date: date
    days_to_end: int
    amount: Decimal
    currency: str
    owner_name: str
    status: Literal["pending", "in_progress", "completed", "cancelled"]
    notes: str | None
    outcome_notes: str | None
    new_contract_id: str | None
    completed_at: datetime | None


# --- Tickets -------------------------------------------------------------------

class TicketPayload(BaseModel):
    client_id: str
    contract_id: str | None = None
    contact_id: str | None = None
    title: str = Field(min_length=3, max_length=160)
    description: str | None = Field(default=None, max_length=10000)
    category: TicketCategory = "support"
    priority: TicketPriority = "normal"
    assignee_user_id: str | None = None
    due_date: date | None = None

    @field_validator("title")
    @classmethod
    def normalize(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        return clean_block(value)


class TicketCommentRequest(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    is_internal: bool = False
    status: TicketStatus | None = None

    @field_validator("body")
    @classmethod
    def normalize(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("body is required")
        return value


class TicketCommentResponse(BaseModel):
    id: str
    user_id: str
    user_name: str
    body: str
    is_internal: bool
    status_change: str | None
    created_at: datetime


class TicketResponse(BaseModel):
    id: str
    folio: str
    client_id: str
    client_name: str
    contract_id: str | None
    contract_folio: str | None
    contact_id: str | None
    contact_name: str | None
    title: str
    description: str | None
    category: TicketCategory
    priority: TicketPriority
    status: TicketStatus
    assignee_user_id: str | None
    assignee_name: str | None
    reporter_name: str
    due_date: date | None
    is_overdue: bool
    resolved_at: datetime | None
    closed_at: datetime | None
    comments_count: int
    created_at: datetime
    updated_at: datetime


class TicketDetail(TicketResponse):
    comments: list[TicketCommentResponse]


# --- Documentos ----------------------------------------------------------------

class DocumentResponse(BaseModel):
    id: str
    entity_type: DocumentEntity
    entity_id: str
    filename: str
    content_type: str
    size: int
    description: str | None
    uploaded_by: str | None
    created_at: datetime
