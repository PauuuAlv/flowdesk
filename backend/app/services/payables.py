"""Reglas de cuentas por pagar: vencimiento, pagado, saldo y estado de pago.

Una sola fuente para la orden de compra, los pagos y la pantalla de cuentas
por pagar.

Vencimiento según las condiciones pactadas (copiadas del proveedor a la orden):
- Crédito: entrega esperada (o emisión, si no hay) + días de crédito.
- Contado: se paga al recibir → la entrega esperada (o emisión).
- Anticipo: se paga antes de surtir → la fecha de emisión.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.services.audit_report import resolve_timezone

DEFAULT_TIMEZONE = "America/Mexico_City"
ZERO = Decimal("0.00")
# Estados de orden que no generan cuenta por pagar.
NOT_PAYABLE = {"draft", "cancelled"}


def local_today(tz: str | None = None) -> date:
    """"Hoy" en la zona horaria del usuario (el servidor trabaja en UTC)."""
    return datetime.now(resolve_timezone(tz or DEFAULT_TIMEZONE)).date()


def due_date(order) -> date:
    base = order.expected_date or order.issue_date
    if order.payment_terms == "credit":
        return base + timedelta(days=order.credit_days or 0)
    if order.payment_terms == "advance":
        return order.issue_date
    return base


def paid_amount(order) -> Decimal:
    return sum((p.amount for p in order.payments if p.status == "applied"), ZERO)


def balance(order) -> Decimal:
    return max(order.total - paid_amount(order), ZERO)


def payment_status(order) -> str:
    """unpaid | partial | paid. Un borrador o una orden cancelada no se pagan."""
    if order.status in NOT_PAYABLE:
        return "not_payable"
    paid = paid_amount(order)
    if paid <= ZERO:
        return "unpaid"
    return "paid" if paid >= order.total else "partial"


def is_payable(order) -> bool:
    return order.status not in NOT_PAYABLE and balance(order) > ZERO


def days_overdue(order, today: date) -> int:
    """Días de atraso (0 si no está vencida o ya se pagó)."""
    if not is_payable(order):
        return 0
    return max((today - due_date(order)).days, 0)
