"""Cobros de clientes por cotizaciones aceptadas y cuentas por cobrar."""
import uuid
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.audit import record_event
from app.core.database import get_db
from app.models.client_payment import ClientPayment
from app.models.quote import Quote
from app.models.user import User
from app.schemas.supplier_payment import CreateSupplierPaymentRequest, PaymentMethod, PaymentStatus, VoidSupplierPaymentRequest
from app.security.permissions import require_permission
from app.services import file_storage, payables
from app.services import receivables as service

# Montado en /api/quotes/{quote_id}/collections
quote_router = APIRouter()
# Montado en /api/receivables
receivables_router = APIRouter()

RECEIPTS_FOLDER = "client_receipts"
METHOD_LABELS = {"transfer": "transferencia", "cash": "efectivo", "check": "cheque", "card": "tarjeta", "other": "otro método"}


class ClientPaymentResponse(BaseModel):
    id: str
    quote_id: str
    quote_folio: str
    client_id: str
    client_name: str
    payment_date: date
    amount: Decimal
    currency: str
    method: PaymentMethod
    reference: str | None
    notes: str | None
    status: PaymentStatus
    void_reason: str | None
    receipt_filename: str | None
    receipt_size: int | None
    created_at: datetime


class QuoteCollection(BaseModel):
    """Estado de cobro de una venta."""

    quote_id: str
    quote_folio: str
    client_id: str
    client_name: str
    owner_name: str
    issue_date: date
    currency: str
    total: Decimal
    collected: Decimal
    balance: Decimal
    status: str  # unpaid | partial | paid
    payment_terms: str
    credit_days: int
    due_date: date | None
    days_to_due: int | None
    delivered: bool
    payments: list[ClientPaymentResponse] = []


class ReceivablesSummary(BaseModel):
    currency: str
    pending: Decimal
    overdue: Decimal
    due_next_7_days: Decimal
    collected: Decimal
    sales: int


class ReceivablesResponse(BaseModel):
    today: date
    summary: list[ReceivablesSummary]
    sales: list[QuoteCollection]


def _payment(p: ClientPayment) -> ClientPaymentResponse:
    return ClientPaymentResponse(
        id=str(p.id), quote_id=str(p.quote_id), quote_folio=service.quote_folio(p.quote), client_id=str(p.client_id),
        client_name=p.client.company_name, payment_date=p.payment_date, amount=p.amount, currency=p.currency,
        method=p.method, reference=p.reference, notes=p.notes, status=p.status, void_reason=p.void_reason,
        receipt_filename=p.receipt_filename if p.receipt_path else None,
        receipt_size=p.receipt_size if p.receipt_path else None, created_at=p.created_at,
    )


def collection(quote: Quote, payments, first_delivery, today, with_payments=False) -> QuoteCollection:
    due = service.due_date(quote, first_delivery)
    client = quote.client
    return QuoteCollection(
        quote_id=str(quote.id), quote_folio=service.quote_folio(quote), client_id=str(quote.client_id),
        client_name=client.company_name, owner_name=quote.owner.full_name or quote.owner.email,
        issue_date=quote.issue_date, currency=quote.currency, total=service.money(quote.total),
        collected=service.collected(payments), balance=service.balance(quote, payments),
        status=service.collection_status(quote, payments), payment_terms=client.payment_terms or "cash",
        credit_days=client.credit_days or 0, due_date=due, days_to_due=(due - today).days if due else None,
        delivered=first_delivery is not None,
        payments=[_payment(p) for p in payments] if with_payments else [],
    )


def _accepted_quote(db: Session, tenant_id, quote_id) -> Quote:
    quote = db.query(Quote).filter(Quote.id == quote_id, Quote.tenant_id == tenant_id).first()
    if not quote:
        raise HTTPException(404, "Quote not found")
    if quote.status != "accepted":
        raise HTTPException(409, {"code": "QUOTE_NOT_ACCEPTED", "message": "Solo se cobran cotizaciones aceptadas."})
    return quote


def _state(db: Session, quote: Quote) -> QuoteCollection:
    payments = service.payments_by_quote(db, quote.tenant_id, [quote.id])[quote.id]
    first = service.first_deliveries(db, quote.tenant_id, [quote.id]).get(quote.id)
    return collection(quote, payments, first, payables.local_today(), with_payments=True)


def _payment_or_404(db: Session, quote: Quote, payment_id) -> ClientPayment:
    payment = db.query(ClientPayment).filter(ClientPayment.id == payment_id, ClientPayment.quote_id == quote.id).first()
    if not payment:
        raise HTTPException(404, "Payment not found")
    return payment


# --- Cobros de una cotización --------------------------------------------------------

@quote_router.get("", response_model=QuoteCollection)
def get_collection(quote_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_permission("collections.view"))):
    return _state(db, _accepted_quote(db, user.tenant_id, quote_id))


@quote_router.post("", response_model=QuoteCollection, status_code=status.HTTP_201_CREATED)
def create_collection(
    quote_id: uuid.UUID, payload: CreateSupplierPaymentRequest,
    db: Session = Depends(get_db), user: User = Depends(require_permission("collections.create")),
):
    """Registra un cobro; no puede exceder el saldo (no hay saldos a favor)."""
    quote = _accepted_quote(db, user.tenant_id, quote_id)
    payments = service.payments_by_quote(db, user.tenant_id, [quote.id])[quote.id]
    pending = service.balance(quote, payments)
    if payload.amount > pending:
        raise HTTPException(422, {"code": "PAYMENT_EXCEEDS_BALANCE", "balance": str(pending), "currency": quote.currency})
    payment = ClientPayment(
        tenant_id=user.tenant_id, quote_id=quote.id, client_id=quote.client_id, payment_date=payload.payment_date,
        amount=payload.amount, currency=quote.currency, method=payload.method, reference=payload.reference,
        notes=payload.notes, status="applied",
    )
    db.add(payment)
    db.flush()
    folio = service.quote_folio(quote)
    record_event(
        db, "client_payment.created",
        f"Registró un cobro de ${payload.amount:,.2f} {quote.currency} por {METHOD_LABELS[payload.method]} de la venta {folio}",
        tenant_id=user.tenant_id, entity="client_payments", entity_id=payment.id,
        details={"folio": folio, "amount": str(payload.amount), "reference": payload.reference},
    )
    db.commit()
    return _state(db, quote)


@quote_router.post("/{payment_id}/void", response_model=QuoteCollection)
def void_collection(
    quote_id: uuid.UUID, payment_id: uuid.UUID, payload: VoidSupplierPaymentRequest,
    db: Session = Depends(get_db), user: User = Depends(require_permission("collections.void")),
):
    """Anula un cobro registrado por error. Si la comisión de la venta ya se
    liquidó, no se permite (primero se anula la liquidación)."""
    from app.models.finance import CommissionPayment

    quote = _accepted_quote(db, user.tenant_id, quote_id)
    payment = _payment_or_404(db, quote, payment_id)
    if payment.status == "voided":
        raise HTTPException(409, "Payment already voided")
    paid_commission = db.query(CommissionPayment.id).filter(
        CommissionPayment.quote_id == quote.id, CommissionPayment.status == "applied"
    ).first()
    if paid_commission:
        raise HTTPException(409, {"code": "COMMISSION_PAID", "message": "La comisión de esta venta ya se liquidó: anula primero la liquidación."})
    payment.status = "voided"
    payment.void_reason = payload.reason
    folio = service.quote_folio(quote)
    record_event(
        db, "client_payment.voided",
        f"Anuló un cobro de ${payment.amount:,.2f} {payment.currency} de la venta {folio}: {payload.reason}",
        tenant_id=user.tenant_id, entity="client_payments", entity_id=payment.id,
        details={"folio": folio, "reason": payload.reason},
    )
    db.commit()
    return _state(db, quote)


@quote_router.post("/{payment_id}/receipt", response_model=QuoteCollection)
async def upload_receipt(
    quote_id: uuid.UUID, payment_id: uuid.UUID, receipt: UploadFile = File(...),
    db: Session = Depends(get_db), user: User = Depends(require_permission("collections.create")),
):
    quote = _accepted_quote(db, user.tenant_id, quote_id)
    payment = _payment_or_404(db, quote, payment_id)
    if payment.status == "voided":
        raise HTTPException(409, "Payment is voided")
    content, content_type, extension = await file_storage.read_validated(receipt)
    file_storage.delete(RECEIPTS_FOLDER, payment.receipt_path)
    payment.receipt_path = file_storage.save(RECEIPTS_FOLDER, user.tenant_id, payment.id, content, extension)
    payment.receipt_filename = file_storage.clean_filename(receipt.filename, extension, "comprobante")
    payment.receipt_content_type = content_type
    payment.receipt_size = len(content)
    record_event(
        db, "client_payment.receipt_attached",
        f"Adjuntó el comprobante {payment.receipt_filename} a un cobro de la venta {service.quote_folio(quote)}",
        tenant_id=user.tenant_id, entity="client_payments", entity_id=payment.id,
    )
    db.commit()
    return _state(db, quote)


@quote_router.get("/{payment_id}/receipt")
def download_receipt(
    quote_id: uuid.UUID, payment_id: uuid.UUID,
    db: Session = Depends(get_db), user: User = Depends(require_permission("collections.view")),
):
    quote = _accepted_quote(db, user.tenant_id, quote_id)
    payment = _payment_or_404(db, quote, payment_id)
    return file_storage.file_response(RECEIPTS_FOLDER, payment.receipt_path, payment.receipt_filename, payment.receipt_content_type)


@quote_router.delete("/{payment_id}/receipt", status_code=status.HTTP_204_NO_CONTENT)
def delete_receipt(
    quote_id: uuid.UUID, payment_id: uuid.UUID,
    db: Session = Depends(get_db), user: User = Depends(require_permission("collections.create")),
):
    quote = _accepted_quote(db, user.tenant_id, quote_id)
    payment = _payment_or_404(db, quote, payment_id)
    if not payment.receipt_path:
        raise HTTPException(404, "Receipt not found")
    file_storage.delete(RECEIPTS_FOLDER, payment.receipt_path)
    payment.receipt_path = payment.receipt_filename = payment.receipt_content_type = None
    payment.receipt_size = None
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Cuentas por cobrar ----------------------------------------------------------------

@receivables_router.get("", response_model=ReceivablesResponse)
def list_receivables(
    client_id: uuid.UUID | None = None,
    include_paid: bool = False,
    tz: str | None = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("collections.view")),
):
    """Ventas (cotizaciones aceptadas) con saldo, de la más atrasada a la más
    lejana, con totales por moneda: por cobrar, vencido, vence en 7 días y cobrado."""
    today = payables.local_today(tz)
    query = db.query(Quote).filter(Quote.tenant_id == user.tenant_id, Quote.status == "accepted")
    if client_id:
        query = query.filter(Quote.client_id == client_id)
    quotes = query.all()
    ids = [q.id for q in quotes]
    payments = service.payments_by_quote(db, user.tenant_id, ids)
    firsts = service.first_deliveries(db, user.tenant_id, ids)
    totals: dict = defaultdict(lambda: {"pending": Decimal("0"), "overdue": Decimal("0"), "soon": Decimal("0"), "collected": Decimal("0"), "sales": 0})
    rows = []
    for quote in quotes:
        state = collection(quote, payments[quote.id], firsts.get(quote.id), today)
        bucket = totals[quote.currency]
        bucket["collected"] += state.collected
        if state.balance > 0:
            bucket["pending"] += state.balance
            bucket["sales"] += 1
            if state.days_to_due is not None and state.days_to_due < 0:
                bucket["overdue"] += state.balance
            elif state.days_to_due is not None and state.days_to_due <= 7:
                bucket["soon"] += state.balance
        if state.balance > 0 or include_paid:
            rows.append(state)
    far = date.max
    rows.sort(key=lambda r: (r.balance <= 0, r.due_date or far, r.quote_folio))
    return ReceivablesResponse(
        today=today,
        summary=[
            ReceivablesSummary(currency=c, pending=v["pending"], overdue=v["overdue"], due_next_7_days=v["soon"],
                               collected=v["collected"], sales=v["sales"])
            for c, v in sorted(totals.items())
        ],
        sales=rows,
    )


@receivables_router.get("/payments", response_model=list[ClientPaymentResponse])
def list_payments(
    client_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("collections.view")),
):
    """Historial de cobros (incluye anulados), del más reciente al más antiguo."""
    query = db.query(ClientPayment).filter(ClientPayment.tenant_id == user.tenant_id)
    if client_id:
        query = query.filter(ClientPayment.client_id == client_id)
    if date_from:
        query = query.filter(ClientPayment.payment_date >= date_from)
    if date_to:
        query = query.filter(ClientPayment.payment_date <= date_to)
    rows = query.order_by(ClientPayment.payment_date.desc(), ClientPayment.created_at.desc()).limit(500).all()
    return [_payment(p) for p in rows]
