from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.core.plans import is_plan_downgrade
from app.services.subscriptions import activate_subscription, create_simulated_payment, next_renewal


def tenant(**overrides):
    values = {
        "plan_key": "basic",
        "billing_cycle": "monthly",
        "subscription_renews_at": None,
        "subscription_started_at": None,
        "subscription_status": "active",
        "is_active": True,
        "trial_ends_at": None,
        "grace_ends_at": None,
        "cancel_at_period_end": False,
        "max_users": 5,
        "max_clients": 100,
        "max_products": 100,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_early_renewal_preserves_the_paid_period():
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    current_renewal = now + timedelta(days=12)
    company = tenant(subscription_started_at=now - timedelta(days=18), subscription_renews_at=current_renewal)

    activate_subscription(company, "basic", "monthly", now)

    assert company.subscription_renews_at == next_renewal(current_renewal, "monthly")
    assert company.subscription_started_at == now - timedelta(days=18)


def test_upgrade_activates_a_new_period_immediately():
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    company = tenant(subscription_renews_at=now + timedelta(days=12))

    activate_subscription(company, "professional", "monthly", now)

    assert company.plan_key == "professional"
    assert company.subscription_started_at == now
    assert company.subscription_renews_at == next_renewal(now, "monthly")


def test_plan_levels_identify_downgrades():
    assert is_plan_downgrade("professional", "basic") is True
    assert is_plan_downgrade("basic", "professional") is False
    assert is_plan_downgrade("professional", "professional") is False


def test_failed_upgrade_does_not_remove_current_access():
    now = datetime.now(timezone.utc)
    company = tenant(id="tenant-test", subscription_renews_at=now + timedelta(days=12))

    payment = create_simulated_payment(company, "professional", "monthly", approved=False)

    assert payment.status == "failed"
    assert company.plan_key == "basic"
    assert company.subscription_status == "active"
    assert company.grace_ends_at is None
