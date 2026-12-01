"""Utilidad por operación: costos, gastos y comisiones."""
import uuid
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.audit import record_event
from app.core.database import get_db
from app.models.finance import CommissionPayment, OperationExpense
from app.models.quote import Quote, QuoteItem
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.profitability import (
    CommissionPaymentResponse,
    CommissionSettingsRequest,
    CommissionSettingsResponse,
    CostLineResponse,
    CostReviewRequest,
    CreateExpenseRequest,
    CurrencyTotals,
    ExpenseResponse,
    OperationDetail,
    OperationOrder,
    OperationSummary,
    OperationsResponse,
    PayCommissionRequest,
    SellerRate,
    VoidCommissionRequest,
)
from app.security.permissions import require_permission
from app.services import profitability as service

router = APIRouter()

ZERO = Decimal("0")
CATEGORY_LABELS = {
    "freight": "flete",
    "installation": "instalación",
    "travel": "viáticos",
    "fees": "honorarios",
    "other": "otro gasto",
}


def _tenant(db: Session, tenant_id) -> Tenant:
    return db.query(Tenant).filter(Tenant.id == tenant_id).one()


def _accepted_quote(db: Session, tenant_id, quote_id: uuid.UUID) -> Quote:
    quote = db.query(Quote).filter(Quote.id == quote_id, Quote.tenant_id == tenant_id).first()
    if not quote:
        raise HTTPException(404, "Quote not found")
    if quote.status != "accepted":
        raise HTTPException(409, {"code": "QUOTE_NOT_ACCEPTED", "message": "Solo las cotizaciones aceptadas son operaciones."})
    return quote


def _expense(row: OperationExpense) -> ExpenseResponse:
    return ExpenseResponse(
        id=str(row.id), expense_date=row.expense_date, category=row.category, description=row.description,
        amount=row.amount, currency=row.currency, reference=row.reference, notes=row.notes, created_at=row.created_at,
    )


def commission_response(row: CommissionPayment) -> CommissionPaymentResponse:
    return CommissionPaymentResponse(
        id=str(row.id), quote_id=str(row.quote_id), quote_folio=service.quote_folio(row.quote),
        client_name=row.quote.client.company_name, user_id=str(row.user_id),
        user_name=row.user.full_name or row.user.email, basis=row.basis, base_amount=row.base_amount, rate=row.rate,
        amount=row.amount, currency=row.currency, paid_date=row.paid_date, reference=row.reference, notes=row.notes,
        status=row.status, void_reason=row.void_reason, created_at=row.created_at,
    )


def summary(op: service.Operation) -> OperationSummary:
    quote = op.quote
    return OperationSummary(
        quote_id=str(quote.id), quote_folio=service.quote_folio(quote), client_id=str(quote.client_id),
        client_name=quote.client.company_name, owner_user_id=str(quote.owner_user_id),
        owner_name=quote.owner.full_name or quote.owner.email, issue_date=quote.issue_date, currency=op.currency,
        revenue=op.revenue, purchase_cost=op.purchase_cost, expenses=op.expenses, profit=op.profit,
        margin=op.margin, has_missing_cost=op.has_missing_cost, needs_cost_review=op.needs_cost_review,
        profit_confirmed=op.profit_confirmed, missing_sale_amount=op.missing_sale_amount,
        commission_rate=op.commission_rate,
        commission_basis=op.commission_basis, commission_amount=op.commission_amount,
        commission_status=op.commission_status, total_with_tax=op.total_with_tax, collected=op.collected,
        collected_net=op.collected_net, balance=op.balance, collection_status=op.collection_status,
        realized_profit=op.realized_profit,
    )


def _detail(op: service.Operation, db: Session | None = None) -> OperationDetail:
    overrides = {str(item.id): item.cost_override for item in op.quote.items}
    confirmed_by = None
    if db is not None and op.quote.profit_confirmed_by:
        who = db.get(User, op.quote.profit_confirmed_by)
        confirmed_by = (who.full_name or who.email) if who else None
    return OperationDetail(
        **summary(op).model_dump(),
        commission_base=op.commission_base,
        lines=[
            CostLineResponse(
                quote_item_id=line.quote_item_id, description=line.description, quantity=line.quantity,
                sale_amount=line.sale_amount, cost_amount=line.cost_amount,
                profit=line.sale_amount - line.cost_amount, source=line.source,
                missing_quantity=line.missing_quantity,
                cost_override=overrides.get(line.quote_item_id) if line.quote_item_id else None,
            )
            for line in op.lines
        ],
        orders=[
            OperationOrder(
                id=str(o.id), folio=service.po_folio(o), supplier_name=o.supplier.company_name, status=o.status,
                currency=o.currency, subtotal=o.subtotal, total=o.total,
            )
            for o in sorted(op.orders, key=lambda o: o.sequence)
        ],
        expense_items=[_expense(e) for e in op.expense_rows],
        commission_payment=commission_response(op.commission_payment) if op.commission_payment else None,
        warnings=op.warnings,
        profit_confirmed_at=op.quote.profit_confirmed_at,
        profit_confirmed_by_name=confirmed_by,
    )


def totals_by_currency(ops: list[service.Operation], policy: str = "warn") -> list[CurrencyTotals]:
    """Totales por moneda. Con la política `exclude`, las operaciones con partidas sin
    costo que nadie ha confirmado no se suman a la venta, el costo ni la utilidad."""
    buckets: dict = defaultdict(lambda: defaultdict(Decimal))
    for op in ops:
        b = buckets[op.currency]
        if op.needs_cost_review:
            b["pending_review"] += 1
            if policy == "exclude":
                b["excluded"] += 1
                continue
        b["revenue"] += op.revenue
        b["purchase_cost"] += op.purchase_cost
        b["expenses"] += op.expenses
        b["profit"] += op.profit
        b["operations"] += 1
        b["collected"] += op.collected
        b["collected_net"] += op.collected_net
        b["receivable"] += op.balance
        b["realized_profit"] += op.realized_profit
        if op.commission_status == "paid":
            b["commission_paid"] += op.commission_amount
        elif op.commission_status == "awaiting_collection":
            b["commission_awaiting"] += op.commission_amount
        else:
            b["commission_pending"] += op.commission_amount
    result = []
    for currency, b in sorted(buckets.items()):
        revenue = b["revenue"]
        result.append(
            CurrencyTotals(
                currency=currency, revenue=revenue, purchase_cost=b["purchase_cost"], expenses=b["expenses"],
                profit=b["profit"],
                margin=(b["profit"] / revenue * 100).quantize(Decimal("0.1")) if revenue > ZERO else None,
                commission_pending=b["commission_pending"], commission_paid=b["commission_paid"],
                commission_awaiting=b["commission_awaiting"], collected=b["collected"],
                collected_net=b["collected_net"], receivable=b["receivable"], realized_profit=b["realized_profit"],
                operations=int(b["operations"]), pending_review=int(b["pending_review"]),
                excluded=int(b["excluded"]),
            )
        )
    return result


def _operation(db: Session, tenant_id, quote_id: uuid.UUID) -> service.Operation:
    quote = _accepted_quote(db, tenant_id, quote_id)
    return service.operations(db, _tenant(db, tenant_id), [quote])[0]


# --- Operaciones -----------------------------------------------------------------

@router.get("", response_model=OperationsResponse)
def list_operations(
    date_from: date | None = None,
    date_to: date | None = None,
    owner_user_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("profitability.view")),
):
    """Cotizaciones aceptadas con su venta, costo, gastos, utilidad y comisión."""
    quotes = service.accepted_quotes(db, user.tenant_id, date_from=date_from, date_to=date_to, owner_user_id=owner_user_id)
    tenant = _tenant(db, user.tenant_id)
    ops = service.operations(db, tenant, quotes)
    policy = tenant.missing_cost_policy or "warn"
    return OperationsResponse(
        missing_cost_policy=policy, totals=totals_by_currency(ops, policy), operations=[summary(op) for op in ops],
    )


# --- Configuración de comisiones ---------------------------------------------------
# (Declarada antes de /{quote_id} para que "settings" no se tome como id.)

def _settings_response(db: Session, tenant: Tenant) -> CommissionSettingsResponse:
    users = (
        db.query(User)
        .filter(User.tenant_id == tenant.id, User.status == "active")
        .order_by(User.full_name, User.email)
        .all()
    )
    return CommissionSettingsResponse(
        commission_rate=tenant.commission_rate,
        commission_basis=tenant.commission_basis,
        missing_cost_policy=tenant.missing_cost_policy or "warn",
        users=[
            SellerRate(
                user_id=str(u.id), name=u.full_name or u.email, email=u.email,
                role=u.assigned_role.name if getattr(u, "assigned_role", None) else None,
                commission_rate=u.commission_rate,
            )
            for u in users
        ],
    )


@router.get("/settings", response_model=CommissionSettingsResponse)
def get_commission_settings(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("profitability.view")),
):
    return _settings_response(db, _tenant(db, user.tenant_id))


@router.put("/settings", response_model=CommissionSettingsResponse)
def update_commission_settings(
    payload: CommissionSettingsRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("commissions.manage")),
):
    """Porcentaje y base de la empresa, y porcentaje propio por vendedor (vacío = el de la empresa)."""
    tenant = _tenant(db, user.tenant_id)
    tenant.commission_rate = payload.commission_rate
    tenant.commission_basis = payload.commission_basis
    if payload.missing_cost_policy:
        tenant.missing_cost_policy = payload.missing_cost_policy
    users = {str(u.id): u for u in db.query(User).filter(User.tenant_id == user.tenant_id).all()}
    for entry in payload.users:
        target = users.get(entry.user_id)
        if not target:
            raise HTTPException(404, "User not found")
        target.commission_rate = entry.commission_rate
    record_event(
        db, "commissions.settings_updated",
        f"Configuró las comisiones: {payload.commission_rate}% sobre "
        f"{'la utilidad' if payload.commission_basis == 'profit' else 'la venta'}",
        tenant_id=user.tenant_id, entity="tenants", entity_id=tenant.id,
        details={"rate": str(payload.commission_rate), "basis": payload.commission_basis},
    )
    db.commit()
    return _settings_response(db, tenant)


@router.get("/commissions", response_model=list[CommissionPaymentResponse])
def list_commission_payments(
    user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("profitability.view")),
):
    """Comisiones liquidadas (incluye anuladas), de la más reciente a la más antigua."""
    query = db.query(CommissionPayment).filter(CommissionPayment.tenant_id == user.tenant_id)
    if user_id:
        query = query.filter(CommissionPayment.user_id == user_id)
    if date_from:
        query = query.filter(CommissionPayment.paid_date >= date_from)
    if date_to:
        query = query.filter(CommissionPayment.paid_date <= date_to)
    rows = query.order_by(CommissionPayment.paid_date.desc(), CommissionPayment.created_at.desc()).limit(500).all()
    return [commission_response(r) for r in rows]


@router.get("/{quote_id}", response_model=OperationDetail)
def get_operation(
    quote_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("profitability.view")),
):
    return _detail(_operation(db, user.tenant_id, quote_id), db)


# --- Revisión de utilidad ------------------------------------------------------------

@router.post("/{quote_id}/cost-review", response_model=OperationDetail)
def review_costs(
    quote_id: uuid.UUID,
    payload: CostReviewRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("expenses.manage")),
):
    """Captura el costo de partidas que no lo tienen y/o confirma que la utilidad es la correcta."""
    quote = _accepted_quote(db, user.tenant_id, quote_id)
    items = {str(item.id): item for item in quote.items}
    changed = []
    for entry in payload.costs:
        item: QuoteItem | None = items.get(entry.quote_item_id)
        if not item:
            raise HTTPException(404, "Quote item not found")
        if item.cost_override != entry.unit_cost:
            item.cost_override = entry.unit_cost
            changed.append({"item": item.description, "unit_cost": str(entry.unit_cost) if entry.unit_cost is not None else None})
    folio = service.quote_folio(quote)
    if changed:
        record_event(
            db, "operation.costs_reviewed", f"Capturó costos de {len(changed)} partida(s) en la operación {folio}",
            tenant_id=user.tenant_id, entity="quotes", entity_id=quote.id, details={"folio": folio, "costs": changed},
        )
    if payload.confirmed is True and not quote.profit_confirmed_at:
        quote.profit_confirmed_at = datetime.now(timezone.utc)
        quote.profit_confirmed_by = user.id
        record_event(
            db, "operation.profit_confirmed", f"Confirmó la utilidad de la operación {folio}",
            tenant_id=user.tenant_id, entity="quotes", entity_id=quote.id, details={"folio": folio},
        )
    elif payload.confirmed is False and quote.profit_confirmed_at:
        quote.profit_confirmed_at = None
        quote.profit_confirmed_by = None
        record_event(
            db, "operation.profit_unconfirmed", f"Quitó la confirmación de utilidad de la operación {folio}",
            tenant_id=user.tenant_id, entity="quotes", entity_id=quote.id, details={"folio": folio},
        )
    db.commit()
    return _detail(_operation(db, user.tenant_id, quote_id), db)


# --- Gastos ------------------------------------------------------------------------

@router.post("/{quote_id}/expenses", response_model=OperationDetail, status_code=status.HTTP_201_CREATED)
def add_expense(
    quote_id: uuid.UUID,
    payload: CreateExpenseRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("expenses.manage")),
):
    quote = _accepted_quote(db, user.tenant_id, quote_id)
    expense = OperationExpense(
        tenant_id=user.tenant_id, quote_id=quote.id, expense_date=payload.expense_date, category=payload.category,
        description=payload.description, amount=payload.amount, currency=payload.currency or quote.currency,
        reference=payload.reference, notes=payload.notes,
    )
    db.add(expense)
    db.flush()
    folio = service.quote_folio(quote)
    record_event(
        db, "operation_expense.created",
        f"Registró un gasto de {CATEGORY_LABELS[payload.category]} de ${payload.amount:,.2f} {expense.currency} "
        f"en la operación {folio}",
        tenant_id=user.tenant_id, entity="operation_expenses", entity_id=expense.id,
        details={"folio": folio, "description": payload.description, "amount": str(payload.amount)},
    )
    db.commit()
    return _detail(_operation(db, user.tenant_id, quote_id), db)


@router.delete("/{quote_id}/expenses/{expense_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_expense(
    quote_id: uuid.UUID,
    expense_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("expenses.manage")),
):
    expense = (
        db.query(OperationExpense)
        .filter(
            OperationExpense.id == expense_id,
            OperationExpense.quote_id == quote_id,
            OperationExpense.tenant_id == user.tenant_id,
        )
        .first()
    )
    if not expense:
        raise HTTPException(404, "Expense not found")
    folio = service.quote_folio(expense.quote)
    record_event(
        db, "operation_expense.deleted",
        f"Eliminó el gasto «{expense.description}» de ${expense.amount:,.2f} {expense.currency} de la operación {folio}",
        tenant_id=user.tenant_id, entity="operation_expenses", entity_id=expense.id,
        details={"folio": folio, "amount": str(expense.amount)},
    )
    db.delete(expense)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Comisión ------------------------------------------------------------------------

@router.post("/{quote_id}/commission", response_model=OperationDetail, status_code=status.HTTP_201_CREATED)
def pay_commission(
    quote_id: uuid.UUID,
    payload: PayCommissionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("commissions.manage")),
):
    """Liquida la comisión del vendedor con el cálculo vigente y la congela."""
    op = _operation(db, user.tenant_id, quote_id)
    if op.commission_payment:
        raise HTTPException(409, {"code": "COMMISSION_ALREADY_PAID", "message": "La comisión ya se liquidó."})
    if op.commission_amount <= ZERO:
        raise HTTPException(422, {"code": "NO_COMMISSION", "message": "Esta operación no genera comisión."})
    if not op.fully_collected:
        raise HTTPException(409, {
            "code": "COMMISSION_NOT_COLLECTED",
            "message": f"La venta aún no está cobrada por completo (saldo ${op.balance:,.2f} {op.currency}). "
                       "La comisión se liquida cuando el cliente termina de pagar.",
            "balance": str(op.balance),
        })
    quote = op.quote
    payment = CommissionPayment(
        tenant_id=user.tenant_id, quote_id=quote.id, user_id=quote.owner_user_id, basis=op.commission_basis,
        base_amount=op.commission_base, rate=op.commission_rate, amount=op.commission_amount,
        currency=op.currency, paid_date=payload.paid_date, reference=payload.reference, notes=payload.notes,
        status="applied",
    )
    db.add(payment)
    db.flush()
    folio = service.quote_folio(quote)
    seller = quote.owner.full_name or quote.owner.email
    record_event(
        db, "commission.paid",
        f"Liquidó la comisión de {seller} por ${op.commission_amount:,.2f} {op.currency} de la operación {folio}",
        tenant_id=user.tenant_id, entity="commission_payments", entity_id=payment.id,
        details={"folio": folio, "seller": seller, "amount": str(op.commission_amount), "rate": str(op.commission_rate)},
    )
    db.commit()
    return _detail(_operation(db, user.tenant_id, quote_id), db)


@router.post("/{quote_id}/commission/{payment_id}/void", response_model=OperationDetail)
def void_commission(
    quote_id: uuid.UUID,
    payment_id: uuid.UUID,
    payload: VoidCommissionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("commissions.manage")),
):
    payment = (
        db.query(CommissionPayment)
        .filter(
            CommissionPayment.id == payment_id,
            CommissionPayment.quote_id == quote_id,
            CommissionPayment.tenant_id == user.tenant_id,
        )
        .first()
    )
    if not payment:
        raise HTTPException(404, "Commission payment not found")
    if payment.status == "voided":
        raise HTTPException(409, "Commission payment already voided")
    payment.status = "voided"
    payment.void_reason = payload.reason
    folio = service.quote_folio(payment.quote)
    record_event(
        db, "commission.voided",
        f"Anuló la comisión de ${payment.amount:,.2f} {payment.currency} de la operación {folio}: {payload.reason}",
        tenant_id=user.tenant_id, entity="commission_payments", entity_id=payment.id,
        details={"folio": folio, "reason": payload.reason},
    )
    db.commit()
    return _detail(_operation(db, user.tenant_id, quote_id), db)
