"""Reglas de cuentas por cobrar: total, cobrado, saldo y vencimiento de cada venta.

Una venta es una cotización aceptada. Se cobra su total CON IVA.

Vencimiento según las condiciones de pago del cliente:
- Anticipo: se cobra antes de surtir → fecha de emisión de la cotización.
- Contado: se cobra al entregar → fecha de la primera entrega realizada; si
  todavía no se entrega nada, la venta aún no vence ("al entregar").
- Crédito: primera entrega realizada (o la emisión, si no hay entregas) más
  los días de crédito.

La parte cobrada SIN IVA (para la utilidad realizada) es proporcional:
cobrado × (venta sin IVA / total con IVA).
"""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.client_payment import ClientPayment
from app.models.delivery import Delivery
from app.models.quote import Quote

ZERO = Decimal("0.00")
MONEY = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value).quantize(MONEY)


def quote_folio(quote: Quote) -> str:
    return f"{quote.prefix or 'COT'}-{quote.issue_date.year}-{quote.sequence:04d}"


def net_amount(quote: Quote) -> Decimal:
    return money(quote.subtotal - (quote.discount or ZERO))


def collected(payments) -> Decimal:
    return money(sum((p.amount for p in payments if p.status == "applied"), ZERO))


def balance(quote: Quote, payments) -> Decimal:
    return max(money(quote.total) - collected(payments), ZERO)


def collection_status(quote: Quote, payments) -> str:
    """unpaid | partial | paid."""
    paid = collected(payments)
    if paid <= ZERO:
        return "unpaid"
    return "paid" if paid >= money(quote.total) else "partial"


def collected_net(quote: Quote, payments) -> Decimal:
    """Parte cobrada sin IVA (proporcional al total de la cotización)."""
    total = money(quote.total)
    if total <= ZERO:
        return ZERO
    return money(collected(payments) * net_amount(quote) / total)


def due_date(quote: Quote, first_delivery: date | None) -> date | None:
    client = quote.client
    terms = getattr(client, "payment_terms", None) or "cash"
    if terms == "advance":
        return quote.issue_date
    if terms == "credit":
        return (first_delivery or quote.issue_date) + timedelta(days=getattr(client, "credit_days", 0) or 0)
    return first_delivery


def first_deliveries(db: Session, tenant_id, quote_ids) -> dict:
    """Fecha (local) de la primera entrega realizada de cada cotización."""
    if not quote_ids:
        return {}
    rows = (
        db.query(Delivery.quote_id, Delivery.delivered_at)
        .filter(Delivery.tenant_id == tenant_id, Delivery.quote_id.in_(quote_ids), Delivery.status == "delivered")
        .all()
    )
    from app.services import payables
    from app.services.audit_report import resolve_timezone

    zone = resolve_timezone(payables.DEFAULT_TIMEZONE)
    result: dict = {}
    for quote_id, delivered_at in rows:
        if delivered_at is None:
            continue
        day = delivered_at.astimezone(zone).date()
        if quote_id not in result or day < result[quote_id]:
            result[quote_id] = day
    return result


def payments_by_quote(db: Session, tenant_id, quote_ids) -> dict:
    result: dict = {qid: [] for qid in quote_ids}
    if not quote_ids:
        return result
    rows = (
        db.query(ClientPayment)
        .filter(ClientPayment.tenant_id == tenant_id, ClientPayment.quote_id.in_(quote_ids))
        .order_by(ClientPayment.payment_date, ClientPayment.created_at)
        .all()
    )
    for row in rows:
        result.setdefault(row.quote_id, []).append(row)
    return result
