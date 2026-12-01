"""Pagos a proveedores y cuentas por pagar."""
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.audit import record_event
from app.core.database import get_db
from app.models.purchase_order import PurchaseOrder
from app.models.supplier_payment import SupplierPayment
from app.models.user import User
from app.schemas.supplier_payment import (
    CreateSupplierPaymentRequest,
    PayableOrder,
    PayablesResponse,
    PayablesSummary,
    SupplierPaymentResponse,
    VoidSupplierPaymentRequest,
)
from app.security.permissions import require_permission
from app.services import file_storage, payables

# Montado en /api/purchase-orders/{order_id}/payments
order_payments_router = APIRouter()
# Montado en /api/payables
payables_router = APIRouter()

METHOD_LABELS = {"transfer": "transferencia", "cash": "efectivo", "check": "cheque", "card": "tarjeta", "other": "otro método"}


def _folio(order: PurchaseOrder) -> str:
    return f"{order.prefix or 'OC'}-{order.issue_date.year}-{order.sequence:04d}"


def _serialize(payment: SupplierPayment) -> SupplierPaymentResponse:
    order = payment.purchase_order
    return SupplierPaymentResponse(
        id=str(payment.id),
        purchase_order_id=str(payment.purchase_order_id),
        purchase_order_folio=_folio(order),
        supplier_id=str(payment.supplier_id),
        supplier_name=payment.supplier.company_name,
        payment_date=payment.payment_date,
        amount=payment.amount,
        currency=payment.currency,
        method=payment.method,
        reference=payment.reference,
        notes=payment.notes,
        status=payment.status,
        void_reason=payment.void_reason,
        receipt_filename=payment.receipt_filename if payment.receipt_path else None,
        receipt_content_type=payment.receipt_content_type if payment.receipt_path else None,
        receipt_size=payment.receipt_size if payment.receipt_path else None,
        created_at=payment.created_at,
    )


def _order_or_404(db: Session, tenant_id, order_id: uuid.UUID) -> PurchaseOrder:
    order = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == order_id, PurchaseOrder.tenant_id == tenant_id)
        .first()
    )
    if not order:
        raise HTTPException(404, "Purchase order not found")
    return order


# --- Pagos de una orden -------------------------------------------------------

@order_payments_router.get("", response_model=list[SupplierPaymentResponse])
def list_order_payments(
    order_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payments.view")),
):
    order = _order_or_404(db, user.tenant_id, order_id)
    return [_serialize(p) for p in sorted(order.payments, key=lambda p: (p.payment_date, p.created_at))]


@order_payments_router.post("", response_model=SupplierPaymentResponse, status_code=status.HTTP_201_CREATED)
def create_order_payment(
    order_id: uuid.UUID,
    payload: CreateSupplierPaymentRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payments.create")),
):
    """Registra un pago. No se paga un borrador ni una orden cancelada, y el
    pago no puede exceder el saldo (no se generan saldos a favor)."""
    order = _order_or_404(db, user.tenant_id, order_id)
    if order.status in payables.NOT_PAYABLE:
        raise HTTPException(409, "Only sent or received purchase orders can be paid")
    pending = payables.balance(order)
    if payload.amount > pending:
        raise HTTPException(422, {"code": "PAYMENT_EXCEEDS_BALANCE", "balance": str(pending), "currency": order.currency})
    payment = SupplierPayment(
        tenant_id=user.tenant_id,
        purchase_order_id=order.id,
        supplier_id=order.supplier_id,
        payment_date=payload.payment_date,
        amount=payload.amount,
        currency=order.currency,
        method=payload.method,
        reference=payload.reference,
        notes=payload.notes,
        status="applied",
    )
    order.payments.append(payment)
    db.flush()
    folio = _folio(order)
    record_event(
        db,
        "supplier_payment.created",
        f"Registró un pago de ${payload.amount:,.2f} {order.currency} por {METHOD_LABELS[payload.method]} a la orden {folio}",
        tenant_id=user.tenant_id,
        entity="supplier_payments",
        entity_id=payment.id,
        details={"folio": folio, "amount": str(payload.amount), "reference": payload.reference},
    )
    db.commit()
    db.refresh(payment)
    return _serialize(payment)


@order_payments_router.post("/{payment_id}/void", response_model=SupplierPaymentResponse)
def void_order_payment(
    order_id: uuid.UUID,
    payment_id: uuid.UUID,
    payload: VoidSupplierPaymentRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payments.void")),
):
    """Anula un pago registrado por error (deja de contar para el saldo)."""
    order = _order_or_404(db, user.tenant_id, order_id)
    payment = next((p for p in order.payments if p.id == payment_id), None)
    if not payment:
        raise HTTPException(404, "Payment not found")
    if payment.status == "voided":
        raise HTTPException(409, "Payment already voided")
    payment.status = "voided"
    payment.void_reason = payload.reason
    folio = _folio(order)
    record_event(
        db,
        "supplier_payment.voided",
        f"Anuló un pago de ${payment.amount:,.2f} {payment.currency} de la orden {folio}: {payload.reason}",
        tenant_id=user.tenant_id,
        entity="supplier_payments",
        entity_id=payment.id,
        details={"folio": folio, "amount": str(payment.amount), "reason": payload.reason},
    )
    db.commit()
    db.refresh(payment)
    return _serialize(payment)


# --- Comprobante del pago ------------------------------------------------------

RECEIPTS_FOLDER = "payment_receipts"


def _clean_filename(name: str | None, extension: str) -> str:
    return file_storage.clean_filename(name, extension, "comprobante")


def _payment_or_404(db: Session, tenant_id, order_id: uuid.UUID, payment_id: uuid.UUID):
    order = _order_or_404(db, tenant_id, order_id)
    payment = next((p for p in order.payments if p.id == payment_id), None)
    if not payment:
        raise HTTPException(404, "Payment not found")
    return order, payment


@order_payments_router.post("/{payment_id}/receipt", response_model=SupplierPaymentResponse)
async def upload_payment_receipt(
    order_id: uuid.UUID,
    payment_id: uuid.UUID,
    receipt: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payments.create")),
):
    """Adjunta (o reemplaza) el comprobante del pago: PDF, JPG, PNG o WebP de hasta 10 MB."""
    order, payment = _payment_or_404(db, user.tenant_id, order_id, payment_id)
    if payment.status == "voided":
        raise HTTPException(409, "Payment is voided")
    content, content_type, extension = await file_storage.read_validated(receipt)
    file_storage.delete(RECEIPTS_FOLDER, payment.receipt_path)
    payment.receipt_path = file_storage.save(RECEIPTS_FOLDER, user.tenant_id, payment.id, content, extension)
    payment.receipt_filename = _clean_filename(receipt.filename, extension)
    payment.receipt_content_type = content_type
    payment.receipt_size = len(content)
    folio = _folio(order)
    record_event(
        db,
        "supplier_payment.receipt_attached",
        f"Adjuntó el comprobante {payment.receipt_filename} al pago de ${payment.amount:,.2f} {payment.currency} de la orden {folio}",
        tenant_id=user.tenant_id,
        entity="supplier_payments",
        entity_id=payment.id,
        details={"folio": folio, "filename": payment.receipt_filename, "size": len(content)},
    )
    db.commit()
    db.refresh(payment)
    return _serialize(payment)


@order_payments_router.get("/{payment_id}/receipt")
def download_payment_receipt(
    order_id: uuid.UUID,
    payment_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payments.view")),
):
    _, payment = _payment_or_404(db, user.tenant_id, order_id, payment_id)
    return file_storage.file_response(
        RECEIPTS_FOLDER, payment.receipt_path, payment.receipt_filename, payment.receipt_content_type
    )


@order_payments_router.delete("/{payment_id}/receipt", status_code=status.HTTP_204_NO_CONTENT)
def delete_payment_receipt(
    order_id: uuid.UUID,
    payment_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payments.create")),
):
    order, payment = _payment_or_404(db, user.tenant_id, order_id, payment_id)
    if not payment.receipt_path:
        raise HTTPException(404, "Receipt not found")
    filename = payment.receipt_filename
    file_storage.delete(RECEIPTS_FOLDER, payment.receipt_path)
    payment.receipt_path = payment.receipt_filename = payment.receipt_content_type = None
    payment.receipt_size = None
    folio = _folio(order)
    record_event(
        db,
        "supplier_payment.receipt_removed",
        f"Quitó el comprobante {filename} del pago de ${payment.amount:,.2f} {payment.currency} de la orden {folio}",
        tenant_id=user.tenant_id,
        entity="supplier_payments",
        entity_id=payment.id,
        details={"folio": folio, "filename": filename},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Cuentas por pagar ----------------------------------------------------------

@payables_router.get("", response_model=PayablesResponse)
def list_payables(
    supplier_id: uuid.UUID | None = None,
    tz: str | None = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payments.view")),
):
    """Órdenes con saldo pendiente, de la más próxima a vencer a la más lejana,
    con totales por moneda: pendiente, vencido y por vencer en 7 días."""
    today = payables.local_today(tz)
    query = db.query(PurchaseOrder).filter(
        PurchaseOrder.tenant_id == user.tenant_id,
        PurchaseOrder.status.notin_(payables.NOT_PAYABLE),
    )
    if supplier_id:
        query = query.filter(PurchaseOrder.supplier_id == supplier_id)
    rows: list[PayableOrder] = []
    totals: dict[str, dict[str, Decimal | int]] = defaultdict(
        lambda: {"pending": Decimal("0"), "overdue": Decimal("0"), "soon": Decimal("0"), "orders": 0}
    )
    for order in query.all():
        if not payables.is_payable(order):
            continue
        due = payables.due_date(order)
        pending = payables.balance(order)
        rows.append(
            PayableOrder(
                id=str(order.id),
                folio=_folio(order),
                supplier_id=str(order.supplier_id),
                supplier_name=order.supplier.company_name,
                status=order.status,
                issue_date=order.issue_date,
                due_date=due,
                days_overdue=payables.days_overdue(order, today),
                days_to_due=(due - today).days,
                payment_terms=order.payment_terms,
                credit_days=order.credit_days,
                currency=order.currency,
                total=order.total,
                paid_amount=payables.paid_amount(order),
                balance=pending,
                payment_status=payables.payment_status(order),
            )
        )
        bucket = totals[order.currency]
        bucket["pending"] += pending
        bucket["orders"] += 1
        if due < today:
            bucket["overdue"] += pending
        elif (due - today).days <= 7:
            bucket["soon"] += pending
    rows.sort(key=lambda r: (r.due_date, r.folio))
    summary = [
        PayablesSummary(currency=c, pending=v["pending"], overdue=v["overdue"], due_next_7_days=v["soon"], orders=v["orders"])
        for c, v in sorted(totals.items())
    ]
    return PayablesResponse(today=today, summary=summary, orders=rows)


@payables_router.get("/payments", response_model=list[SupplierPaymentResponse])
def list_payments(
    supplier_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("payments.view")),
):
    """Historial de pagos (incluye anulados), del más reciente al más antiguo."""
    query = db.query(SupplierPayment).filter(SupplierPayment.tenant_id == user.tenant_id)
    if supplier_id:
        query = query.filter(SupplierPayment.supplier_id == supplier_id)
    if date_from:
        query = query.filter(SupplierPayment.payment_date >= date_from)
    if date_to:
        query = query.filter(SupplierPayment.payment_date <= date_to)
    payments = query.order_by(SupplierPayment.payment_date.desc(), SupplierPayment.created_at.desc()).limit(500).all()
    return [_serialize(p) for p in payments]
