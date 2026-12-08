from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.platform_admin import PlanKey, SubscriptionStatus


class TenantPlanUsage(BaseModel):
    users: int
    clients: int
    products: int


class TenantPlanOption(BaseModel):
    key: PlanKey
    name: str
    max_users: int
    max_clients: int
    max_products: int
    features: list[str]
    monthly_price_mxn: int
    annual_price_mxn: int
    included_users: int
    is_active: bool


class SubscriptionPaymentResponse(BaseModel):
    id: str
    plan_key: PlanKey
    billing_cycle: Literal["monthly", "annual"]
    amount_mxn: int
    status: Literal["pending", "paid", "failed"]
    provider: str
    paid_at: datetime | None
    created_at: datetime


class PlanChangeRequestResponse(BaseModel):
    id: str
    tenant_id: str
    tenant_name: str
    requested_by_name: str
    requested_by_email: str
    current_plan_key: PlanKey
    requested_plan_key: PlanKey
    status: Literal["pending", "approved", "rejected"]
    note: str | None
    created_at: datetime


class TenantPlanResponse(BaseModel):
    plan_key: PlanKey
    plan_name: str
    subscription_status: SubscriptionStatus
    subscription_started_at: datetime
    subscription_renews_at: datetime | None
    billing_email: str | None
    billing_cycle: Literal["monthly", "annual"]
    trial_ends_at: datetime | None
    grace_ends_at: datetime | None
    cancel_at_period_end: bool
    max_users: int
    max_clients: int
    max_products: int
    usage: TenantPlanUsage
    plans: list[TenantPlanOption]
    current_request: PlanChangeRequestResponse | None
    recent_payments: list[SubscriptionPaymentResponse]
    payment_provider_enabled: bool
    payment_simulation_enabled: bool


class CreatePlanChangeRequest(BaseModel):
    requested_plan_key: PlanKey
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def clean_note(self):
        self.note = self.note.strip() if self.note else None
        return self


class ResolvePlanChangeRequest(BaseModel):
    status: Literal["approved", "rejected"]


class SimulateSubscriptionPayment(BaseModel):
    plan_key: PlanKey
    billing_cycle: Literal["monthly", "annual"] = "monthly"
    result: Literal["approved", "declined"] = "approved"


class CreateCheckoutRequest(BaseModel):
    plan_key: PlanKey
    billing_cycle: Literal["monthly", "annual"] = "monthly"


class CheckoutResponse(BaseModel):
    payment_id: str
    checkout_url: str
    provider: Literal["mercado_pago"] = "mercado_pago"
