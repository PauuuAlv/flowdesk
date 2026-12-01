"""Reportes de compras, inventario, utilidad y comisiones.

Cada reporte devuelve agrupaciones listas para mostrar y las filas de detalle
para exportar. Los importes nunca mezclan monedas: cada agrupación va por
moneda.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.inventory import InventoryMovement
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder
from app.models.tenant import Tenant
from app.models.user import User
from app.security.permissions import require_permission
from app.services import inventory, payables
from app.services import profitability as service

router = APIRouter()
ZERO = Decimal("0")


def _range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    today = payables.local_today()
    start = date_from or today.replace(month=1, day=1)
    end = date_to or today
    if start > end:
        raise HTTPException(422, {"code": "INVALID_RANGE", "message": "La fecha inicial es posterior a la final."})
    return start, end


def _margin(profit: Decimal, revenue: Decimal) -> Decimal | None:
    return (profit / revenue * 100).quantize(Decimal("0.1")) if revenue > ZERO else None


class Row(BaseModel):
    """Fila genérica de agrupación: etiqueta, moneda y valores numéricos."""

    key: str
    label: str
    currency: str | None = None
    values: dict[str, Decimal | int | None]


class Report(BaseModel):
    date_from: date
    date_to: date
    totals: list[Row]
    groups: dict[str, list[Row]]
    rows: list[dict]
    # Avisos del reporte (p. ej. utilidad con partidas sin costo).
    notices: list[str] = []
    # Operaciones cuya utilidad hay que revisar (partidas sin costo sin confirmar).
    review: list[dict] = []


def _rows(buckets: dict, labels: dict | None = None, *, sort_by: str | None = None, reverse=True) -> list[Row]:
    result = [
        Row(key=key, label=(labels or {}).get(key, key), currency=currency, values=dict(values))
        for (key, currency), values in buckets.items()
    ]
    if sort_by:
        result.sort(key=lambda r: (r.values.get(sort_by) or 0), reverse=reverse)
    else:
        result.sort(key=lambda r: (r.key, r.currency or ""))
    return result


# --- Compras ---------------------------------------------------------------------

@router.get("/purchases", response_model=Report)
def purchases_report(
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("reports.view")),
):
    """Órdenes de compra emitidas en el periodo (sin borradores ni canceladas)."""
    start, end = _range(date_from, date_to)
    today = payables.local_today()
    orders = (
        db.query(PurchaseOrder)
        .filter(
            PurchaseOrder.tenant_id == user.tenant_id,
            PurchaseOrder.issue_date.between(start, end),
            PurchaseOrder.status.notin_(payables.NOT_PAYABLE),
        )
        .order_by(PurchaseOrder.issue_date, PurchaseOrder.sequence)
        .all()
    )
    totals: dict = defaultdict(lambda: defaultdict(Decimal))
    by_supplier: dict = defaultdict(lambda: defaultdict(Decimal))
    by_month: dict = defaultdict(lambda: defaultdict(Decimal))
    supplier_names: dict = {}
    rows = []
    for order in orders:
        paid = payables.paid_amount(order)
        balance = payables.balance(order)
        overdue = balance if payables.days_overdue(order, today) > 0 else ZERO
        for bucket in (
            totals[("total", order.currency)],
            by_supplier[(str(order.supplier_id), order.currency)],
            by_month[(order.issue_date.strftime("%Y-%m"), order.currency)],
        ):
            bucket["orders"] += 1
            bucket["subtotal"] += order.subtotal
            bucket["total"] += order.total
            bucket["paid"] += paid
            bucket["balance"] += balance
            bucket["overdue"] += overdue
        supplier_names[str(order.supplier_id)] = order.supplier.company_name
        rows.append({
            "folio": service.po_folio(order),
            "fecha": order.issue_date.isoformat(),
            "proveedor": order.supplier.company_name,
            "estado": order.status,
            "moneda": order.currency,
            "subtotal": str(order.subtotal),
            "total": str(order.total),
            "pagado": str(paid),
            "saldo": str(balance),
            "vencimiento": payables.due_date(order).isoformat(),
        })
    return Report(
        date_from=start, date_to=end,
        totals=_rows(totals, {"total": "Total"}),
        groups={
            "by_supplier": _rows(by_supplier, supplier_names, sort_by="total"),
            "by_month": _rows(by_month),
        },
        rows=rows,
    )


# --- Inventario ----------------------------------------------------------------

@router.get("/inventory", response_model=Report)
def inventory_report(
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("reports.view")),
):
    """Valor del inventario por categoría (hoy), productos bajo mínimo y
    movimientos del periodo por origen y por producto."""
    start, end = _range(date_from, date_to)
    products = (
        db.query(Product)
        .filter(Product.tenant_id == user.tenant_id, Product.item_type == "product")
        .order_by(Product.name)
        .all()
    )
    totals: dict = defaultdict(lambda: defaultdict(Decimal))
    by_category: dict = defaultdict(lambda: defaultdict(Decimal))
    low: dict = {}
    rows = []
    for product in products:
        if product.status != "active" and product.stock_quantity == 0:
            continue
        currency = product.cost_currency or product.currency
        value = inventory.stock_value(product)
        category = product.category.name if product.category else "Sin categoría"
        for bucket in (totals[("value", currency)], by_category[(category, currency)]):
            bucket["products"] += 1
            bucket["units"] += product.stock_quantity
            bucket["value"] += value
        if inventory.is_low(product) or (product.stock_quantity <= 0 and product.status == "active"):
            low[(str(product.id), None)] = {
                "stock": product.stock_quantity, "min_stock": product.min_stock,
            }
        rows.append({
            "sku": product.sku,
            "producto": product.name,
            "categoria": category,
            "existencia": str(product.stock_quantity),
            "minimo": str(product.min_stock),
            "costo_promedio": str(product.average_cost) if product.average_cost is not None else "",
            "moneda": currency,
            "valor": str(value),
        })
    names = {str(p.id): p.name for p in products}

    movements = (
        db.query(InventoryMovement)
        .filter(InventoryMovement.tenant_id == user.tenant_id, InventoryMovement.movement_date.between(start, end))
        .all()
    )
    by_source: dict = defaultdict(lambda: defaultdict(Decimal))
    by_product: dict = defaultdict(lambda: defaultdict(Decimal))
    for movement in movements:
        direction = "entries" if movement.quantity > 0 else "exits"
        by_source[(movement.source, None)]["movements"] += 1
        by_source[(movement.source, None)][direction] += abs(movement.quantity)
        product_bucket = by_product[(str(movement.product_id), None)]
        product_bucket["movements"] += 1
        product_bucket[direction] += abs(movement.quantity)
        names.setdefault(str(movement.product_id), movement.product.name)
    source_labels = {
        "purchase_receipt": "Recepción de compras",
        "delivery": "Entregas a clientes",
        "manual": "Entradas y salidas manuales",
        "count": "Ajustes por conteo",
    }
    return Report(
        date_from=start, date_to=end,
        totals=_rows(totals, {"value": "Valor del inventario"}),
        groups={
            "by_category": _rows(by_category, sort_by="value"),
            "low_stock": _rows(low, names),
            "by_source": _rows(by_source, source_labels),
            "top_products": _rows(by_product, names, sort_by="movements")[:15],
        },
        rows=rows,
    )


# --- Utilidad ----------------------------------------------------------------

def _operations(db: Session, tenant_id, start: date, end: date):
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).one()
    quotes = service.accepted_quotes(db, tenant_id, date_from=start, date_to=end)
    return service.operations(db, tenant, quotes)


def _add_profit(bucket, op: service.Operation) -> None:
    bucket["operations"] += 1
    bucket["revenue"] += op.revenue
    bucket["purchase_cost"] += op.purchase_cost
    bucket["expenses"] += op.expenses
    bucket["profit"] += op.profit
    bucket["collected_net"] += op.collected_net
    bucket["realized_profit"] += op.realized_profit


def _with_margin(rows: list[Row]) -> list[Row]:
    for row in rows:
        row.values["margin"] = _margin(row.values.get("profit") or ZERO, row.values.get("revenue") or ZERO)
    return rows


@router.get("/profit", response_model=Report)
def profit_report(
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("reports.view")),
):
    """Utilidad de las operaciones (cotizaciones aceptadas emitidas en el periodo)."""
    start, end = _range(date_from, date_to)
    ops = _operations(db, user.tenant_id, start, end)
    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    policy = tenant.missing_cost_policy or "warn"
    review: list[dict] = []
    totals: dict = defaultdict(lambda: defaultdict(Decimal))
    by_month: dict = defaultdict(lambda: defaultdict(Decimal))
    by_seller: dict = defaultdict(lambda: defaultdict(Decimal))
    by_client: dict = defaultdict(lambda: defaultdict(Decimal))
    sellers, clients, rows = {}, {}, []
    for op in ops:
        quote = op.quote
        sellers[str(quote.owner_user_id)] = quote.owner.full_name or quote.owner.email
        clients[str(quote.client_id)] = quote.client.company_name
        if op.needs_cost_review:
            review.append({
                "quote_id": str(quote.id), "folio": service.quote_folio(quote),
                "client": quote.client.company_name, "seller": sellers[str(quote.owner_user_id)],
                "currency": op.currency, "profit": str(op.profit), "missing_sale": str(op.missing_sale_amount),
                "excluded": policy == "exclude",
            })
        excluded = op.needs_cost_review and policy == "exclude"
        if op.needs_cost_review:
            # Se marca en el total, el vendedor y el cliente para avisar en cada fila.
            for bucket in (
                totals[("total", op.currency)],
                by_seller[(str(quote.owner_user_id), op.currency)],
                by_client[(str(quote.client_id), op.currency)],
            ):
                bucket["pending_review"] += 1
        for bucket in () if excluded else (
            totals[("total", op.currency)],
            by_month[(quote.issue_date.strftime("%Y-%m"), op.currency)],
            by_seller[(str(quote.owner_user_id), op.currency)],
            by_client[(str(quote.client_id), op.currency)],
        ):
            _add_profit(bucket, op)
        rows.append({
            "operacion": service.quote_folio(quote),
            "fecha": quote.issue_date.isoformat(),
            "cliente": quote.client.company_name,
            "vendedor": sellers[str(quote.owner_user_id)],
            "moneda": op.currency,
            "venta": str(op.revenue),
            "costo": str(op.purchase_cost),
            "gastos": str(op.expenses),
            "utilidad": str(op.profit),
            "cobrado_sin_iva": str(op.collected_net),
            "utilidad_realizada": str(op.realized_profit),
            "margen": str(op.margin) if op.margin is not None else "",
            "costo_incompleto": ("confirmado" if op.profit_confirmed else "por revisar") if op.has_missing_cost else "no",
            "en_totales": "no" if excluded else "sí",
        })
    notices = []
    if review:
        notices.append(
            f"{len(review)} operación(es) tienen partidas sin costo registrado: "
            + ("no se suman a la utilidad hasta que captures su costo o confirmes su utilidad."
               if policy == "exclude" else
               "su utilidad aparece completa y puede estar sobrestimada. Captura su costo o confirma que es correcta.")
        )
    return Report(
        date_from=start, date_to=end,
        totals=_with_margin(_rows(totals, {"total": "Total"})),
        groups={
            "by_month": _with_margin(_rows(by_month)),
            "by_seller": _with_margin(_rows(by_seller, sellers, sort_by="profit")),
            "by_client": _with_margin(_rows(by_client, clients, sort_by="profit"))[:15],
        },
        rows=rows,
        notices=notices,
        review=review,
    )


# --- Comisiones ----------------------------------------------------------------

@router.get("/commissions", response_model=Report)
def commissions_report(
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("reports.view")),
):
    """Comisiones generadas por vendedor en las operaciones del periodo:
    liquidadas y pendientes de pago."""
    start, end = _range(date_from, date_to)
    ops = _operations(db, user.tenant_id, start, end)
    totals: dict = defaultdict(lambda: defaultdict(Decimal))
    by_seller: dict = defaultdict(lambda: defaultdict(Decimal))
    sellers, rows = {}, []
    for op in ops:
        quote = op.quote
        seller_id = str(quote.owner_user_id)
        sellers[seller_id] = quote.owner.full_name or quote.owner.email
        paid = op.commission_amount if op.commission_status == "paid" else ZERO
        awaiting = op.commission_amount if op.commission_status == "awaiting_collection" else ZERO
        pending = op.commission_amount - paid - awaiting
        for bucket in (totals[("total", op.currency)], by_seller[(seller_id, op.currency)]):
            bucket["operations"] += 1
            bucket["revenue"] += op.revenue
            bucket["profit"] += op.profit
            bucket["commission"] += op.commission_amount
            bucket["paid"] += paid
            bucket["pending"] += pending
            bucket["awaiting"] += awaiting
        payment = op.commission_payment
        rows.append({
            "operacion": service.quote_folio(quote),
            "fecha": quote.issue_date.isoformat(),
            "cliente": quote.client.company_name,
            "vendedor": sellers[seller_id],
            "moneda": op.currency,
            "base": "utilidad" if op.commission_basis == "profit" else "venta",
            "monto_base": str(op.commission_base),
            "porcentaje": str(op.commission_rate),
            "comision": str(op.commission_amount),
            "estado": {"paid": "liquidada", "pending": "por liquidar", "awaiting_collection": "esperando cobro",
                       "none": "sin comisión"}[op.commission_status],
            "venta_cobrada": "sí" if op.fully_collected else "no",
            "fecha_pago": payment.paid_date.isoformat() if payment else "",
            "referencia": (payment.reference or "") if payment else "",
        })
    return Report(
        date_from=start, date_to=end,
        totals=_rows(totals, {"total": "Total"}),
        groups={"by_seller": _rows(by_seller, sellers, sort_by="commission")},
        rows=rows,
    )


# --- Ventas (RF-068) -------------------------------------------------------------

@router.get("/sales", response_model=Report)
def sales_report(
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("reports.view")),
):
    """Cotizaciones emitidas en el periodo: lo vendido (aceptadas) por mes,
    vendedor y cliente, y la tasa de cierre (aceptadas / decididas)."""
    from app.models.quote import Quote

    start, end = _range(date_from, date_to)
    quotes = (
        db.query(Quote)
        .filter(Quote.tenant_id == user.tenant_id, Quote.issue_date.between(start, end))
        .order_by(Quote.issue_date, Quote.sequence)
        .all()
    )
    totals: dict = defaultdict(lambda: defaultdict(Decimal))
    by_month: dict = defaultdict(lambda: defaultdict(Decimal))
    by_seller: dict = defaultdict(lambda: defaultdict(Decimal))
    by_client: dict = defaultdict(lambda: defaultdict(Decimal))
    by_status: dict = defaultdict(lambda: defaultdict(Decimal))
    sellers, clients, rows = {}, {}, []
    status_labels = {"draft": "Borrador", "sent": "Enviada", "accepted": "Aceptada", "rejected": "Rechazada", "expired": "Vencida"}
    today = payables.local_today()
    for quote in quotes:
        status = "expired" if quote.status == "sent" and quote.valid_until < today else quote.status
        net = quote.subtotal - (quote.discount or ZERO)
        sellers[str(quote.owner_user_id)] = quote.owner.full_name or quote.owner.email
        clients[str(quote.client_id)] = quote.client.company_name
        status_bucket = by_status[(status, quote.currency)]
        status_bucket["quotes"] += 1
        status_bucket["amount"] += net
        decided = status in ("accepted", "rejected")
        for bucket in (
            totals[("total", quote.currency)],
            by_month[(quote.issue_date.strftime("%Y-%m"), quote.currency)],
            by_seller[(str(quote.owner_user_id), quote.currency)],
        ):
            bucket["quotes"] += 1
            bucket["decided"] += 1 if decided else 0
            if status == "accepted":
                bucket["won"] += 1
                bucket["sales"] += net
                bucket["total_with_tax"] += quote.total
        if status == "accepted":
            client_bucket = by_client[(str(quote.client_id), quote.currency)]
            client_bucket["won"] += 1
            client_bucket["sales"] += net
        rows.append({
            "folio": f"{quote.prefix or 'COT'}-{quote.issue_date.year}-{quote.sequence:04d}",
            "fecha": quote.issue_date.isoformat(),
            "cliente": quote.client.company_name,
            "vendedor": sellers[str(quote.owner_user_id)],
            "estado": status_labels.get(status, status),
            "moneda": quote.currency,
            "importe_sin_iva": str(net),
            "total": str(quote.total),
        })

    def with_rate(rows_: list[Row]) -> list[Row]:
        for row in rows_:
            decided = row.values.get("decided") or 0
            won = row.values.get("won") or 0
            row.values["win_rate"] = (Decimal(won) / Decimal(decided) * 100).quantize(Decimal("0.1")) if decided else None
            row.values["average_ticket"] = (Decimal(row.values.get("sales") or 0) / Decimal(won)).quantize(Decimal("0.01")) if won else None
        return rows_

    return Report(
        date_from=start, date_to=end,
        totals=with_rate(_rows(totals, {"total": "Total"})),
        groups={
            "by_month": with_rate(_rows(by_month)),
            "by_seller": with_rate(_rows(by_seller, sellers, sort_by="sales")),
            "by_client": _rows(by_client, clients, sort_by="sales")[:15],
            "by_status": _rows(by_status, status_labels, sort_by="quotes"),
        },
        rows=rows,
    )


# --- Cobranza ----------------------------------------------------------------------

@router.get("/collections", response_model=Report)
def collections_report(
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("reports.view")),
):
    """Cobros recibidos en el periodo (por mes y por cliente) y lo que cada
    cliente debe hoy (saldo y vencido)."""
    from app.api.v1.collections import collection
    from app.models.client_payment import ClientPayment
    from app.models.quote import Quote
    from app.services import receivables

    start, end = _range(date_from, date_to)
    today = payables.local_today()
    payments = (
        db.query(ClientPayment)
        .filter(ClientPayment.tenant_id == user.tenant_id, ClientPayment.status == "applied",
                ClientPayment.payment_date.between(start, end))
        .order_by(ClientPayment.payment_date)
        .all()
    )
    totals: dict = defaultdict(lambda: defaultdict(Decimal))
    by_month: dict = defaultdict(lambda: defaultdict(Decimal))
    clients: dict = {}
    rows = []
    for p in payments:
        for bucket in (totals[("total", p.currency)], by_month[(p.payment_date.strftime("%Y-%m"), p.currency)]):
            bucket["payments"] += 1
            bucket["collected"] += p.amount
        rows.append({
            "fecha": p.payment_date.isoformat(), "venta": receivables.quote_folio(p.quote), "cliente": p.client.company_name,
            "moneda": p.currency, "monto": str(p.amount), "metodo": p.method, "referencia": p.reference or "",
        })

    quotes = db.query(Quote).filter(Quote.tenant_id == user.tenant_id, Quote.status == "accepted").all()
    ids = [q.id for q in quotes]
    by_quote = receivables.payments_by_quote(db, user.tenant_id, ids)
    firsts = receivables.first_deliveries(db, user.tenant_id, ids)
    by_client: dict = defaultdict(lambda: defaultdict(Decimal))
    for quote in quotes:
        state = collection(quote, by_quote[quote.id], firsts.get(quote.id), today)
        clients[str(quote.client_id)] = quote.client.company_name
        bucket = by_client[(str(quote.client_id), quote.currency)]
        bucket["sales_count"] += 1
        bucket["total_with_tax"] += state.total
        bucket["collected"] += state.collected
        bucket["receivable"] += state.balance
        if state.days_to_due is not None and state.days_to_due < 0:
            bucket["overdue"] += state.balance
        totals[("total", quote.currency)]["receivable"] += state.balance
    return Report(
        date_from=start, date_to=end,
        totals=_rows(totals, {"total": "Total"}),
        groups={
            "by_month": _rows(by_month),
            "by_client": _rows(by_client, clients, sort_by="receivable"),
        },
        rows=rows,
    )


# --- PDF de cualquier reporte (RF-069) ----------------------------------------------

PDF_COLUMNS = {
    "orders": "Órdenes", "subtotal": "Subtotal", "total": "Total", "paid": "Pagado", "balance": "Saldo",
    "overdue": "Vencido", "products": "Productos", "units": "Unidades", "value": "Valor", "stock": "Existencia",
    "min_stock": "Mínimo", "movements": "Movimientos", "entries": "Entradas", "exits": "Salidas",
    "operations": "Operaciones", "revenue": "Venta", "purchase_cost": "Costo", "expenses": "Gastos",
    "profit": "Utilidad", "margin": "Margen %", "commission": "Comisión", "pending": "Por liquidar",
    "quotes": "Cotizaciones", "won": "Ganadas", "sales": "Venta sin IVA", "win_rate": "Cierre %",
    "average_ticket": "Ticket promedio", "amount": "Importe", "decided": "Decididas", "total_with_tax": "Total con IVA",
    "awaiting": "Esperando cobro", "collected_net": "Cobrado sin IVA", "realized_profit": "Utilidad realizada",
    "collected": "Cobrado", "receivable": "Por cobrar", "payments": "Cobros", "sales_count": "Ventas",
    "pending_review": "Sin costo por revisar",
}
PDF_GROUPS = {
    "by_supplier": "Por proveedor", "by_month": "Por mes", "by_category": "Valor por categoría",
    "low_stock": "Por reabastecer", "by_source": "Movimientos por origen", "top_products": "Productos con más movimiento",
    "by_seller": "Por vendedor", "by_client": "Por cliente", "by_status": "Por estado",
}
PDF_TITLES = {
    "purchases": "Reporte de compras", "inventory": "Reporte de inventario", "profit": "Reporte de utilidad",
    "commissions": "Reporte de comisiones", "sales": "Reporte de ventas", "collections": "Reporte de cobranza",
}
MONEY_KEYS = {"awaiting", "collected_net", "realized_profit", "collected", "receivable", "subtotal", "total", "paid", "balance", "overdue", "value", "revenue", "purchase_cost", "expenses",
              "profit", "commission", "pending", "sales", "average_ticket", "amount", "total_with_tax"}


def render_report_pdf(kind: str, report: Report, company: str):
    import io
    from html import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def fmt(key: str, value, currency: str | None) -> str:
        if value is None:
            return "—"
        if key in MONEY_KEYS:
            return f"${Decimal(value):,.2f} {currency or ''}".strip()
        if key in ("margin", "win_rate"):
            return f"{Decimal(value):.1f}"
        if isinstance(value, Decimal):
            return f"{value:,.0f}" if value == value.to_integral() else f"{value:,.2f}"
        return str(value)

    styles = getSampleStyleSheet()
    navy, line, soft = colors.HexColor("#142a38"), colors.HexColor("#dfe4e8"), colors.HexColor("#f6f8fa")
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(letter), leftMargin=1.4 * cm, rightMargin=1.4 * cm,
                            topMargin=1.4 * cm, bottomMargin=1.4 * cm)
    story = [
        Paragraph(f"<b>{PDF_TITLES[kind]}</b>", styles["Title"]),
        Paragraph(f"{escape(company)} · del {report.date_from.strftime('%d/%m/%Y')} al {report.date_to.strftime('%d/%m/%Y')}",
                  styles["Normal"]),
        Spacer(1, 12),
    ]
    for notice in report.notices:
        story.extend([Paragraph(f"<font color='#9a5b00'><b>Aviso:</b> {escape(notice)}</font>", styles["Normal"]), Spacer(1, 8)])

    def table_for(title: str, rows: list[Row]):
        if not rows:
            return
        keys = list(dict.fromkeys(k for r in rows for k in r.values))
        several = len({x.currency for x in rows}) > 1
        data = [["Concepto", *(PDF_COLUMNS.get(k, k) for k in keys)]]
        for r in rows:
            label = escape(r.label) + (f" ({r.currency})" if r.currency and several else "")
            data.append([Paragraph(label, styles["BodyText"]), *(fmt(k, r.values.get(k), r.currency) for k in keys)])
        table = Table(data, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), navy), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("GRID", (0, 0), (-1, -1), 0.3, line),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, soft]), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.extend([Paragraph(f"<b>{title}</b>", styles["Heading3"]), table, Spacer(1, 10)])

    table_for("Totales", report.totals)
    for key, rows in report.groups.items():
        table_for(PDF_GROUPS.get(key, key), rows)
    if len(story) == 3:
        story.append(Paragraph("Sin datos en el periodo.", styles["Normal"]))
    doc.build(story)
    buffer.seek(0)
    return buffer


@router.get("/{kind}/pdf")
def report_pdf(
    kind: str,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("reports.view")),
):
    """Versión PDF del reporte: totales y cada agrupación en tablas."""
    from fastapi.responses import StreamingResponse

    builders = {
        "purchases": purchases_report, "inventory": inventory_report, "profit": profit_report,
        "commissions": commissions_report, "sales": sales_report, "collections": collections_report,
    }
    if kind not in builders:
        raise HTTPException(404, "Report not found")
    report = builders[kind](date_from, date_to, db, user)
    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
    buffer = render_report_pdf(kind, report, tenant.name if tenant else "")
    filename = f"reporte-{kind}-{report.date_from}-a-{report.date_to}.pdf"
    return StreamingResponse(buffer, media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})
