"""Costos, gastos, utilidad y comisión de cada operación.

Una operación es una cotización aceptada. Todo se calcula sin IVA y en la
moneda de la cotización; lo que esté en otra moneda no se suma (no hay tipo
de cambio) y se reporta como advertencia.

- Venta: subtotal − descuento de la cotización.
- Costo de compra, por partida:
  1. Lo comprado para esa partida en órdenes de compra de la cotización
     (enviadas o recibidas; los borradores y canceladas no cuentan).
  2. Si quedó cantidad sin orden y es un producto con costo promedio, se toma
     del inventario (se vendió de existencias).
  3. Si no, se estima con el costo del proveedor más barato registrado en la
     misma moneda (queda marcado como estimado).
  4. Si aun así falta, la partida queda "sin costo" y se avisa.
  Además, los conceptos de las órdenes que no se ligaron a una partida
  (fletes del proveedor, accesorios…) suman al costo.
- Gastos: los gastos de operación registrados (flete, instalación…).
- Utilidad = venta − costo − gastos; margen = utilidad / venta.
- Comisión del vendedor (dueño de la cotización): porcentaje propio o el de la
  empresa, sobre la utilidad o sobre la venta según la configuración. Si la
  base es negativa, la comisión es 0. Una comisión liquidada queda congelada.
- Cobranza: lo cobrado al cliente (con IVA), su parte sin IVA y la utilidad
  realizada = cobrado sin IVA − costo − gastos. La comisión solo se puede
  liquidar cuando la venta está cobrada por completo; antes queda "esperando
  cobro".
"""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.finance import CommissionPayment, OperationExpense
from app.models.purchase_order import PurchaseOrder
from app.models.quote import Quote
from app.models.supplier import Supplier, SupplierProduct
from app.models.tenant import Tenant

ZERO = Decimal("0")
MONEY = Decimal("0.01")
COST_STATUSES = ("sent", "partial", "received")


def money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY)


def quote_folio(quote: Quote) -> str:
    return f"{quote.prefix or 'COT'}-{quote.issue_date.year}-{quote.sequence:04d}"


def po_folio(order: PurchaseOrder) -> str:
    return f"{order.prefix or 'OC'}-{order.issue_date.year}-{order.sequence:04d}"


@dataclass
class CostLine:
    quote_item_id: str | None
    description: str
    quantity: Decimal
    sale_amount: Decimal
    cost_amount: Decimal
    source: str  # purchase_order | inventory | estimate | manual | mixed | missing | extra
    missing_quantity: Decimal = ZERO


@dataclass
class Operation:
    quote: Quote
    currency: str
    revenue: Decimal
    purchase_cost: Decimal
    expenses: Decimal
    lines: list[CostLine]
    orders: list[PurchaseOrder]
    expense_rows: list[OperationExpense]
    warnings: list[str] = field(default_factory=list)
    commission_rate: Decimal = ZERO
    commission_basis: str = "profit"
    commission_base: Decimal = ZERO
    commission_amount: Decimal = ZERO
    commission_payment: CommissionPayment | None = None
    total_with_tax: Decimal = ZERO
    collected: Decimal = ZERO
    collected_net: Decimal = ZERO
    collection_status: str = "unpaid"

    @property
    def balance(self) -> Decimal:
        return max(self.total_with_tax - self.collected, ZERO)

    @property
    def realized_profit(self) -> Decimal:
        """Utilidad con lo realmente cobrado (sin IVA)."""
        return self.collected_net - self.purchase_cost - self.expenses

    @property
    def fully_collected(self) -> bool:
        return self.collection_status == "paid"

    @property
    def profit(self) -> Decimal:
        return self.revenue - self.purchase_cost - self.expenses

    @property
    def margin(self) -> Decimal | None:
        if self.revenue <= ZERO:
            return None
        return (self.profit / self.revenue * 100).quantize(Decimal("0.1"))

    @property
    def has_missing_cost(self) -> bool:
        return any(line.source == "missing" or line.missing_quantity > ZERO for line in self.lines)

    @property
    def profit_confirmed(self) -> bool:
        return getattr(self.quote, "profit_confirmed_at", None) is not None

    @property
    def needs_cost_review(self) -> bool:
        """Tiene partidas sin costo y nadie ha confirmado que su utilidad sea la correcta."""
        return self.has_missing_cost and not self.profit_confirmed

    @property
    def missing_sale_amount(self) -> Decimal:
        """Venta de lo que no tiene costo: cuánto de la utilidad podría estar sobrestimado."""
        total = ZERO
        for line in self.lines:
            if line.missing_quantity > ZERO and line.quantity > ZERO:
                total += line.sale_amount * line.missing_quantity / line.quantity
        return money(total)

    @property
    def commission_status(self) -> str:
        """paid | pending (cobrada, lista para liquidar) | awaiting_collection | none."""
        if self.commission_payment:
            return "paid"
        if self.commission_amount <= ZERO:
            return "none"
        return "pending" if self.fully_collected else "awaiting_collection"


def commission_rate_for(quote: Quote, tenant: Tenant) -> Decimal:
    owner_rate = quote.owner.commission_rate if quote.owner else None
    return Decimal(owner_rate if owner_rate is not None else tenant.commission_rate or 0)


def _orders_by_quote(db: Session, tenant_id, quote_ids) -> dict:
    result: dict = defaultdict(list)
    if not quote_ids:
        return result
    orders = (
        db.query(PurchaseOrder)
        .filter(
            PurchaseOrder.tenant_id == tenant_id,
            PurchaseOrder.quote_id.in_(quote_ids),
            PurchaseOrder.status.in_(COST_STATUSES),
        )
        .all()
    )
    for order in orders:
        result[order.quote_id].append(order)
    return result


def _expenses_by_quote(db: Session, tenant_id, quote_ids) -> dict:
    result: dict = defaultdict(list)
    if not quote_ids:
        return result
    rows = (
        db.query(OperationExpense)
        .filter(OperationExpense.tenant_id == tenant_id, OperationExpense.quote_id.in_(quote_ids))
        .order_by(OperationExpense.expense_date)
        .all()
    )
    for row in rows:
        result[row.quote_id].append(row)
    return result


def _commissions_by_quote(db: Session, tenant_id, quote_ids) -> dict:
    if not quote_ids:
        return {}
    rows = (
        db.query(CommissionPayment)
        .filter(
            CommissionPayment.tenant_id == tenant_id,
            CommissionPayment.quote_id.in_(quote_ids),
            CommissionPayment.status == "applied",
        )
        .all()
    )
    return {row.quote_id: row for row in rows}


def _cheapest_offers(db: Session, tenant_id, quotes) -> dict:
    """(producto, moneda) → costo más bajo entre proveedores activos."""
    product_ids = {i.product_id for q in quotes for i in q.items if i.product_id}
    if not product_ids:
        return {}
    rows = (
        db.query(SupplierProduct.product_id, SupplierProduct.currency, SupplierProduct.cost)
        .join(Supplier, Supplier.id == SupplierProduct.supplier_id)
        .filter(
            SupplierProduct.tenant_id == tenant_id,
            SupplierProduct.product_id.in_(product_ids),
            Supplier.status == "active",
        )
        .all()
    )
    offers: dict = {}
    for product_id, currency, cost in rows:
        key = (product_id, currency)
        if cost is not None and (key not in offers or cost < offers[key]):
            offers[key] = cost
    return offers


def build_operation(quote: Quote, tenant: Tenant, orders, expenses, payment, offers=None, client_payments=None) -> Operation:
    currency = quote.currency
    warnings: list[str] = []
    po_cost: dict = defaultdict(Decimal)
    po_qty: dict = defaultdict(Decimal)
    extra_lines: list[CostLine] = []
    for order in orders:
        if order.currency != currency:
            warnings.append(f"La orden {po_folio(order)} está en {order.currency} y no se suma al costo.")
            continue
        for item in order.items:
            amount = money(item.quantity * item.unit_cost)
            if item.quote_item_id:
                po_cost[item.quote_item_id] += amount
                po_qty[item.quote_item_id] += item.quantity
            else:
                extra_lines.append(
                    CostLine(None, f"{item.description} ({po_folio(order)})", item.quantity, ZERO, amount, "extra")
                )

    lines: list[CostLine] = []
    for item in quote.items:
        sale = money(item.amount)
        cost = po_cost[item.id]
        covered = min(po_qty[item.id], item.quantity)
        remaining = item.quantity - covered
        source = "purchase_order" if covered > ZERO else "missing"
        missing = ZERO
        if remaining > ZERO:
            product = item.product
            offer = (offers or {}).get((item.product_id, currency)) if product else None
            # Un costo en cero no cuenta como costo registrado: la utilidad saldría completa.
            override = getattr(item, "cost_override", None)
            if override is not None:
                cost += money(remaining * override)
                source = "mixed" if covered > ZERO else "manual"
            elif product and product.average_cost and product.cost_currency == currency:
                cost += money(remaining * product.average_cost)
                source = "mixed" if covered > ZERO else "inventory"
            elif offer:
                cost += money(remaining * offer)
                source = "mixed" if covered > ZERO else "estimate"
            else:
                missing = remaining
                if covered > ZERO:
                    source = "purchase_order"
        lines.append(CostLine(str(item.id), item.description, item.quantity, sale, money(cost), source, missing))
    lines.extend(extra_lines)

    expense_total = ZERO
    for expense in expenses:
        if expense.currency != currency:
            warnings.append(f"El gasto «{expense.description}» está en {expense.currency} y no se suma.")
            continue
        expense_total += expense.amount

    revenue = money(quote.subtotal - (quote.discount or ZERO))
    operation = Operation(
        quote=quote,
        currency=currency,
        revenue=revenue,
        purchase_cost=money(sum((line.cost_amount for line in lines), ZERO)),
        expenses=money(expense_total),
        lines=lines,
        orders=orders,
        expense_rows=expenses,
        warnings=warnings,
    )
    if any(line.source == "estimate" for line in lines):
        operation.warnings.insert(0, "Algunas partidas usan el costo de lista del proveedor (estimado): aún no se compran.")
    if operation.needs_cost_review:
        operation.warnings.insert(
            0,
            "Hay partidas sin costo registrado: la utilidad puede estar sobrestimada. "
            "Captura su costo o confirma que la utilidad es la correcta.",
        )

    from app.services import receivables
    client_payments = client_payments or []
    operation.total_with_tax = money(quote.total)
    operation.collected = receivables.collected(client_payments)
    operation.collected_net = receivables.collected_net(quote, client_payments)
    operation.collection_status = receivables.collection_status(quote, client_payments)

    if payment:
        operation.commission_payment = payment
        operation.commission_rate = payment.rate
        operation.commission_basis = payment.basis
        operation.commission_base = payment.base_amount
        operation.commission_amount = payment.amount
    else:
        basis = tenant.commission_basis or "profit"
        rate = commission_rate_for(quote, tenant)
        base = operation.profit if basis == "profit" else revenue
        operation.commission_rate = rate
        operation.commission_basis = basis
        operation.commission_base = money(base)
        operation.commission_amount = money(max(base, ZERO) * rate / 100)
    return operation


def operations(db: Session, tenant: Tenant, quotes: list[Quote]) -> list[Operation]:
    ids = [q.id for q in quotes]
    orders = _orders_by_quote(db, tenant.id, ids)
    expenses = _expenses_by_quote(db, tenant.id, ids)
    payments = _commissions_by_quote(db, tenant.id, ids)
    offers = _cheapest_offers(db, tenant.id, quotes)
    from app.services import receivables
    collections = receivables.payments_by_quote(db, tenant.id, ids)
    return [
        build_operation(q, tenant, orders[q.id], expenses[q.id], payments.get(q.id), offers, collections.get(q.id, []))
        for q in quotes
    ]


def accepted_quotes(db: Session, tenant_id, *, date_from=None, date_to=None, owner_user_id=None) -> list[Quote]:
    query = db.query(Quote).filter(Quote.tenant_id == tenant_id, Quote.status == "accepted")
    if date_from:
        query = query.filter(Quote.issue_date >= date_from)
    if date_to:
        query = query.filter(Quote.issue_date <= date_to)
    if owner_user_id:
        query = query.filter(Quote.owner_user_id == owner_user_id)
    return query.order_by(Quote.issue_date.desc(), Quote.sequence.desc()).all()
