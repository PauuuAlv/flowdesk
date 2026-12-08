import calendar
from datetime import datetime, timedelta, timezone

from app.core.plans import get_plan, get_plan_price
from app.models.subscription_payment import SubscriptionPayment
from app.models.tenant import Tenant


TRIAL_DAYS = 14
GRACE_DAYS = 5


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def next_renewal(start: datetime, billing_cycle: str) -> datetime:
    if billing_cycle == "monthly":
        month = 1 if start.month == 12 else start.month + 1
        year = start.year + (1 if start.month == 12 else 0)
    else:
        month, year = start.month, start.year + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return start.replace(year=year, month=month, day=day)


def initialize_trial(tenant: Tenant, now: datetime | None = None) -> None:
    now = now or utcnow()
    tenant.subscription_status = "trial"
    tenant.subscription_started_at = now
    tenant.trial_ends_at = now + timedelta(days=TRIAL_DAYS)
    tenant.subscription_renews_at = tenant.trial_ends_at
    tenant.billing_cycle = "monthly"
    tenant.grace_ends_at = None
    tenant.cancel_at_period_end = False


def apply_plan(tenant: Tenant, plan_key: str) -> None:
    plan = get_plan(plan_key)
    tenant.plan_key = plan_key
    tenant.max_users = plan["max_users"]
    tenant.max_clients = plan["max_clients"]
    tenant.max_products = plan["max_products"]


def activate_subscription(tenant: Tenant, plan_key: str, billing_cycle: str, now: datetime | None = None) -> None:
    now = now or utcnow()
    renews_from = now
    is_early_renewal = (
        tenant.plan_key == plan_key
        and tenant.billing_cycle == billing_cycle
        and tenant.subscription_renews_at is not None
        and tenant.subscription_renews_at > now
    )
    if is_early_renewal:
        renews_from = tenant.subscription_renews_at
    apply_plan(tenant, plan_key)
    tenant.billing_cycle = billing_cycle
    tenant.subscription_status = "active"
    tenant.is_active = True
    if not is_early_renewal:
        tenant.subscription_started_at = now
    tenant.subscription_renews_at = next_renewal(renews_from, billing_cycle)
    tenant.trial_ends_at = None
    tenant.grace_ends_at = None
    tenant.cancel_at_period_end = False


def create_simulated_payment(tenant: Tenant, plan_key: str, billing_cycle: str, approved: bool) -> SubscriptionPayment:
    now = utcnow()
    payment = SubscriptionPayment(
        tenant_id=tenant.id, plan_key=plan_key, billing_cycle=billing_cycle,
        amount_mxn=get_plan_price(plan_key, billing_cycle),
        status="paid" if approved else "failed", provider="simulation",
        provider_reference=f"sim-{tenant.id}-{int(now.timestamp() * 1000)}",
        paid_at=now if approved else None,
        failure_reason=None if approved else "Pago rechazado durante la simulación",
    )
    if approved:
        activate_subscription(tenant, plan_key, billing_cycle, now)
    else:
        has_valid_subscription = (
            tenant.subscription_status == "active"
            and tenant.subscription_renews_at
            and tenant.subscription_renews_at > now
        )
        has_valid_trial = (
            tenant.subscription_status == "trial"
            and tenant.trial_ends_at
            and tenant.trial_ends_at > now
        )
        if not has_valid_subscription and not has_valid_trial:
            tenant.subscription_status = "grace_period"
            tenant.is_active = True
            tenant.grace_ends_at = now + timedelta(days=GRACE_DAYS)
    return payment


def refresh_subscription_state(tenant: Tenant, now: datetime | None = None) -> bool:
    """Aplica vencimientos al consultar la empresa. Devuelve True si hubo cambios."""
    now = now or utcnow()
    if tenant.subscription_status == "trial" and tenant.trial_ends_at and tenant.trial_ends_at <= now:
        tenant.subscription_status = "grace_period"
        tenant.grace_ends_at = now + timedelta(days=GRACE_DAYS)
        tenant.is_active = True
        return True
    if tenant.subscription_status in {"active", "payment_pending"} and tenant.subscription_renews_at and tenant.subscription_renews_at <= now:
        tenant.subscription_status = "grace_period"
        tenant.grace_ends_at = now + timedelta(days=GRACE_DAYS)
        tenant.is_active = True
        return True
    if tenant.subscription_status == "grace_period" and tenant.grace_ends_at and tenant.grace_ends_at <= now:
        tenant.subscription_status = "expired"
        tenant.is_active = False
        return True
    return False
