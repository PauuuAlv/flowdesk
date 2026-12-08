from datetime import timedelta
from decimal import Decimal
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.config import settings
from app.core.plans import PLAN_TEMPLATES, get_plan, is_plan_downgrade
from app.models.client import Client
from app.models.plan_change_request import PlanChangeRequest
from app.models.platform_audit import PlatformAuditLog
from app.models.product import Product
from app.models.subscription_payment import SubscriptionPayment
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.tenant_plan import (
    CreatePlanChangeRequest,
    PlanChangeRequestResponse,
    TenantPlanOption,
    TenantPlanResponse,
    TenantPlanUsage,
    SubscriptionPaymentResponse,
    SimulateSubscriptionPayment,
    CreateCheckoutRequest,
    CheckoutResponse,
)
from app.security.permissions import require_permission
from app.services.mercado_pago import MercadoPagoError, create_order, get_order, validate_webhook_signature
from app.services.subscriptions import GRACE_DAYS, activate_subscription, create_simulated_payment, refresh_subscription_state, utcnow

router = APIRouter()


def _request_response(item: PlanChangeRequest, tenant: Tenant, user: User) -> PlanChangeRequestResponse:
    return PlanChangeRequestResponse(
        id=str(item.id), tenant_id=str(tenant.id), tenant_name=tenant.name,
        requested_by_name=user.full_name or user.email, requested_by_email=user.email,
        current_plan_key=item.current_plan_key, requested_plan_key=item.requested_plan_key,
        status=item.status, note=item.note, created_at=item.created_at,
    )


@router.get("", response_model=TenantPlanResponse)
def get_tenant_plan(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("settings.view")),
):
    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    if refresh_subscription_state(tenant):
        db.commit(); db.refresh(tenant)
    pending = db.query(PlanChangeRequest).filter(
        PlanChangeRequest.tenant_id == tenant.id, PlanChangeRequest.status == "pending"
    ).order_by(PlanChangeRequest.created_at.desc()).first()
    plan = get_plan(tenant.plan_key)
    payments = db.query(SubscriptionPayment).filter(
        SubscriptionPayment.tenant_id == tenant.id
    ).order_by(SubscriptionPayment.created_at.desc()).limit(10).all()
    return TenantPlanResponse(
        plan_key=tenant.plan_key, plan_name=plan["name"],
        subscription_status=tenant.subscription_status,
        subscription_started_at=tenant.subscription_started_at,
        subscription_renews_at=tenant.subscription_renews_at,
        billing_email=tenant.billing_email,
        billing_cycle=tenant.billing_cycle,
        trial_ends_at=tenant.trial_ends_at,
        grace_ends_at=tenant.grace_ends_at,
        cancel_at_period_end=tenant.cancel_at_period_end,
        max_users=tenant.max_users, max_clients=tenant.max_clients,
        max_products=tenant.max_products,
        usage=TenantPlanUsage(
            users=db.query(func.count(User.id)).filter(User.tenant_id == tenant.id).scalar() or 0,
            clients=db.query(func.count(Client.id)).filter(Client.tenant_id == tenant.id).scalar() or 0,
            products=db.query(func.count(Product.id)).filter(Product.tenant_id == tenant.id).scalar() or 0,
        ),
        plans=[
            TenantPlanOption(key=key, **value)
            for key, value in PLAN_TEMPLATES.items()
            if value["is_active"] or key == tenant.plan_key
        ],
        current_request=_request_response(pending, tenant, current_user) if pending else None,
        recent_payments=[SubscriptionPaymentResponse(
            id=str(payment.id), plan_key=payment.plan_key,
            billing_cycle=payment.billing_cycle, amount_mxn=payment.amount_mxn,
            status=payment.status, provider=payment.provider,
            paid_at=payment.paid_at, created_at=payment.created_at,
        ) for payment in payments],
        payment_provider_enabled=bool(settings.MERCADO_PAGO_ACCESS_TOKEN and settings.MERCADO_PAGO_WEBHOOK_SECRET and settings.MERCADO_PAGO_WEBHOOK_URL),
        payment_simulation_enabled=settings.PAYMENT_SIMULATION_ENABLED,
    )


@router.post("/simulate-payment", response_model=SubscriptionPaymentResponse, status_code=status.HTTP_201_CREATED)
def simulate_payment(
    payload: SimulateSubscriptionPayment,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("settings.view")),
):
    """Pasarela de desarrollo. Nunca captura dinero; permite probar todo el ciclo
    antes de conectar el proveedor real mediante checkout y webhooks."""
    if not settings.PAYMENT_SIMULATION_ENABLED:
        raise HTTPException(status_code=404, detail="Payment simulation is disabled")
    if current_user.role_key != "admin":
        raise HTTPException(status_code=403, detail="Only tenant administrators can manage billing")
    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    if payload.plan_key == "enterprise":
        raise HTTPException(status_code=409, detail="El plan Empresarial requiere una solicitud y revisión personalizada")
    if not get_plan(payload.plan_key)["is_active"] and payload.plan_key != tenant.plan_key:
        raise HTTPException(status_code=409, detail="El plan seleccionado no está disponible")
    if (
        is_plan_downgrade(tenant.plan_key, payload.plan_key)
        and tenant.subscription_status == "active"
        and tenant.subscription_renews_at
        and tenant.subscription_renews_at > utcnow()
    ):
        raise HTTPException(status_code=409, detail="La reducción de plan estará disponible al finalizar el periodo contratado")
    payment = create_simulated_payment(
        tenant, payload.plan_key, payload.billing_cycle, payload.result == "approved"
    )
    db.add(payment)
    db.add(PlatformAuditLog(
        tenant_id=tenant.id, action="subscription.payment_simulated",
        description=f"Se simuló un pago {'aprobado' if payload.result == 'approved' else 'rechazado'} para {tenant.name}.",
        details={"plan_key": payload.plan_key, "billing_cycle": payload.billing_cycle,
                 "amount_mxn": payment.amount_mxn, "result": payload.result},
    ))
    db.commit(); db.refresh(payment)
    return SubscriptionPaymentResponse(
        id=str(payment.id), plan_key=payment.plan_key, billing_cycle=payment.billing_cycle,
        amount_mxn=payment.amount_mxn, status=payment.status, provider=payment.provider,
        paid_at=payment.paid_at, created_at=payment.created_at,
    )


@router.post("/checkout", response_model=CheckoutResponse, status_code=status.HTTP_201_CREATED)
def create_checkout(
    payload: CreateCheckoutRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("settings.view")),
):
    if current_user.role_key != "admin":
        raise HTTPException(status_code=403, detail="Only tenant administrators can manage billing")
    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    if payload.plan_key == "enterprise":
        raise HTTPException(status_code=409, detail="El plan Empresarial requiere una solicitud y revisión personalizada")
    if not get_plan(payload.plan_key)["is_active"] and payload.plan_key != tenant.plan_key:
        raise HTTPException(status_code=409, detail="El plan seleccionado no está disponible")
    if (
        is_plan_downgrade(tenant.plan_key, payload.plan_key)
        and tenant.subscription_status == "active"
        and tenant.subscription_renews_at
        and tenant.subscription_renews_at > utcnow()
    ):
        raise HTTPException(status_code=409, detail="La reducción de plan estará disponible al finalizar el periodo contratado")
    plan = get_plan(payload.plan_key)
    from app.core.plans import get_plan_price
    payment = SubscriptionPayment(
        tenant_id=tenant.id, plan_key=payload.plan_key, billing_cycle=payload.billing_cycle,
        amount_mxn=get_plan_price(payload.plan_key, payload.billing_cycle),
        status="pending", provider="mercado_pago",
    )
    db.add(payment); db.flush()
    try:
        order = create_order(
            payment_id=str(payment.id), plan_name=plan["name"],
            billing_cycle=payload.billing_cycle, amount_cents=payment.amount_mxn,
        )
    except MercadoPagoError as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail="Payment provider is unavailable") from exc
    payment.provider_reference = order.id
    db.add(PlatformAuditLog(
        tenant_id=tenant.id, action="subscription.checkout_created",
        description=f"Se inició el pago del plan {plan['name']} para {tenant.name}.",
        details={"payment_id": str(payment.id), "billing_cycle": payload.billing_cycle,
                 "amount_mxn": payment.amount_mxn, "provider": "mercado_pago"},
    ))
    db.commit()
    return CheckoutResponse(payment_id=str(payment.id), checkout_url=order.checkout_url)


@router.get("/payments/{payment_id}", response_model=SubscriptionPaymentResponse)
def get_subscription_payment(
    payment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("settings.view")),
):
    payment = db.query(SubscriptionPayment).filter(
        SubscriptionPayment.id == payment_id,
        SubscriptionPayment.tenant_id == current_user.tenant_id,
    ).first()
    if not payment:
        raise HTTPException(status_code=404, detail="Subscription payment not found")
    if payment.status == "pending" and payment.provider == "mercado_pago" and payment.provider_reference:
        try:
            provider_order = get_order(payment.provider_reference)
            _apply_mercado_pago_order(
                db=db,
                payment=payment,
                provider_order=provider_order,
                provider_order_id=payment.provider_reference,
            )
        except MercadoPagoError:
            # La consulta de estado no debe dejar de responder si el proveedor
            # está temporalmente indisponible; el webhook podrá reintentarlo.
            pass
    return SubscriptionPaymentResponse(
        id=str(payment.id), plan_key=payment.plan_key,
        billing_cycle=payment.billing_cycle, amount_mxn=payment.amount_mxn,
        status=payment.status, provider=payment.provider,
        paid_at=payment.paid_at, created_at=payment.created_at,
    )


def _apply_mercado_pago_order(
    *,
    db: Session,
    payment: SubscriptionPayment,
    provider_order: dict,
    provider_order_id: str,
) -> None:
    expected = Decimal(payment.amount_mxn) / Decimal(100)
    order_total = Decimal(str(provider_order.get("total_amount", "0")))
    if provider_order.get("currency") != "MXN" or order_total != expected:
        raise HTTPException(status_code=409, detail="Payment amount does not match")
    if payment.status == "paid":
        return
    tenant = db.query(Tenant).filter(Tenant.id == payment.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    provider_status = provider_order.get("status")
    status_detail = str(provider_order.get("status_detail") or provider_status or "unknown")
    payment.provider_reference = str(provider_order.get("id") or provider_order_id)
    if provider_status == "processed" and status_detail == "accredited":
        paid_total = Decimal(str(provider_order.get("total_paid_amount", "0")))
        if paid_total != expected:
            raise HTTPException(status_code=409, detail="Paid amount does not match")
        payment.status = "paid"; payment.paid_at = utcnow(); payment.failure_reason = None
        activate_subscription(tenant, payment.plan_key, payment.billing_cycle, payment.paid_at)
    elif provider_status in {"failed", "cancelled", "expired", "refunded"}:
        payment.status = "failed"; payment.failure_reason = status_detail
        now = utcnow()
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
            tenant.grace_ends_at = now + timedelta(days=GRACE_DAYS)
            tenant.is_active = True
    db.add(PlatformAuditLog(
        tenant_id=tenant.id, action="subscription.payment_updated",
        description=f"Mercado Pago actualizó el cobro de {tenant.name}: {provider_status}.",
        details={"payment_id": str(payment.id), "provider_order_id": provider_order_id,
                 "provider_status": provider_status},
    ))
    db.commit()


@router.post("/webhooks/mercado-pago", status_code=status.HTTP_200_OK)
def mercado_pago_webhook(
    data_id: str | None = Query(default=None, alias="data.id"),
    event_type: str | None = Query(default=None, alias="type"),
    x_signature: str | None = Header(default=None, alias="x-signature"),
    x_request_id: str | None = Header(default=None, alias="x-request-id"),
    db: Session = Depends(get_db),
):
    """Webhook público: valida la firma y vuelve a consultar la orden. El body o
    la URL de retorno nunca se consideran comprobante de pago."""
    if event_type != "order" or not data_id:
        return {"received": True}
    if not validate_webhook_signature(
        signature=x_signature, request_id=x_request_id, data_id=data_id
    ):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    try:
        provider_order = get_order(data_id)
    except MercadoPagoError as exc:
        raise HTTPException(status_code=503, detail="Could not verify payment") from exc
    reference = provider_order.get("external_reference")
    try:
        reference_id = uuid.UUID(str(reference))
        payment = db.query(SubscriptionPayment).filter(SubscriptionPayment.id == reference_id).first()
    except (TypeError, ValueError):
        payment = None
    if not payment or payment.provider != "mercado_pago":
        raise HTTPException(status_code=404, detail="Subscription payment not found")
    if payment.status == "paid":
        return {"received": True}
    _apply_mercado_pago_order(
        db=db,
        payment=payment,
        provider_order=provider_order,
        provider_order_id=data_id,
    )
    return {"received": True}


@router.post("/change-requests", response_model=PlanChangeRequestResponse, status_code=status.HTTP_201_CREATED)
def request_plan_change(
    payload: CreatePlanChangeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("settings.view")),
):
    if current_user.role_key != "admin":
        raise HTTPException(status_code=403, detail="Only tenant administrators can request plan changes")
    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    if payload.requested_plan_key != "enterprise":
        raise HTTPException(status_code=409, detail="Los planes Básico y Profesional se contratan directamente mediante el pago")
    if not get_plan(payload.requested_plan_key)["is_active"]:
        raise HTTPException(status_code=409, detail="El plan Empresarial no está disponible actualmente")
    if payload.requested_plan_key == tenant.plan_key:
        raise HTTPException(status_code=409, detail="Requested plan is already active")
    existing = db.query(PlanChangeRequest).filter(
        PlanChangeRequest.tenant_id == tenant.id, PlanChangeRequest.status == "pending"
    ).first()
    if existing:
        raise HTTPException(status_code=409, detail="A pending request already exists")
    item = PlanChangeRequest(
        tenant_id=tenant.id, requested_by_user_id=current_user.id,
        current_plan_key=tenant.plan_key, requested_plan_key=payload.requested_plan_key,
        status="pending", note=payload.note,
    )
    db.add(item)
    db.add(PlatformAuditLog(
        tenant_id=tenant.id, action="plan_change.requested",
        description=f"{tenant.name} solicitó cambiar al plan {get_plan(payload.requested_plan_key)['name']}.",
        details={"before": tenant.plan_key, "requested": payload.requested_plan_key},
    ))
    db.commit(); db.refresh(item)
    return _request_response(item, tenant, current_user)
