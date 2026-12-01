"""Exportación e importación CSV de los módulos de compras, operación,
finanzas y servicio (proveedores, órdenes de compra, inventario, cobros,
prospectos, contratos, tickets…).

Mismas reglas que `data_transfer`: claves legibles (RFC, folio, código de
producto, correo), "todo o nada" y actualización de lo que ya existe.

Los registros que el sistema genera solo (entregas, kárdex, comisiones
liquidadas) se exportan pero no se importan. Los pagos, cobros y gastos solo
se agregan: si ya existe uno igual (misma referencia o misma fecha y monto) se
omite, para poder reimportar el mismo archivo sin duplicar.
"""
from __future__ import annotations

import re
from collections import OrderedDict
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import func

from app.models.client_payment import ClientPayment
from app.models.crm_service import Contract, Lead, Ticket
from app.models.delivery import Delivery
from app.models.finance import CommissionPayment, OperationExpense
from app.models.inventory import InventoryMovement
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder, PurchaseOrderItem
from app.models.quote import Quote
from app.models.supplier import Supplier, SupplierProduct
from app.models.supplier_payment import SupplierPayment
from app.services import inventory, payables, receivables
from app.services.data_transfer import (
    MONEY, STATUSES, Entity, ImportContext, Row, RowError, _fmt_decimal, _fmt_dt, yes_no,
)
from app.services.quantities import allows_fractions, fractional_message, is_whole

TERMS = {"cash": "Contado", "credit": "Crédito", "advance": "Anticipo"}
METHODS = {"transfer": "Transferencia", "cash": "Efectivo", "check": "Cheque", "card": "Tarjeta", "other": "Otro"}
PO_STATUSES = {"draft": "Borrador", "sent": "Enviada", "partial": "Recibida parcial", "received": "Recibida", "cancelled": "Cancelada"}
LEAD_STATUSES = {"open": "Abierto", "discarded": "Descartado", "converted": "Convertido"}
LEAD_SOURCES = {"web": "Sitio web", "referral": "Recomendación", "phone": "Llamada", "event": "Evento", "social": "Redes sociales", "other": "Otro"}
CONTRACT_STATUSES = {"active": "Vigente", "cancelled": "Cancelado", "renewed": "Renovado"}
BILLING = {"one_time": "Pago único", "monthly": "Mensual", "quarterly": "Trimestral", "annual": "Anual"}
TICKET_STATUSES = {"open": "Abierto", "in_progress": "En proceso", "resolved": "Resuelto", "closed": "Cerrado"}
TICKET_PRIORITIES = {"low": "Baja", "normal": "Normal", "high": "Alta", "urgent": "Urgente"}
TICKET_CATEGORIES = {"support": "Soporte", "incident": "Incidencia", "request": "Solicitud", "warranty": "Garantía", "other": "Otro"}
EXPENSE_CATEGORIES = {"freight": "Flete", "installation": "Instalación", "travel": "Viáticos", "fees": "Honorarios", "other": "Otro"}
DELIVERY_STATUSES = {"scheduled": "Programada", "in_transit": "En camino", "delivered": "Entregada", "cancelled": "Cancelada"}
MOVEMENT_TYPES = {"in": "Entrada", "out": "Salida", "adjustment": "Ajuste"}
MOVEMENT_SOURCES = {"purchase_receipt": "Recepción de compra", "delivery": "Entrega a cliente", "manual": "Captura manual", "count": "Conteo físico"}
FOLIO = re.compile(r"(?:([A-Z0-9-]{1,12})-\d{4}-)?(\d{1,9})")


def _quote_folio(q: Quote) -> str:
    return f"{q.prefix or 'COT'}-{q.issue_date.year}-{q.sequence:04d}"


def _po_folio(o: PurchaseOrder) -> str:
    return f"{o.prefix or 'OC'}-{o.issue_date.year}-{o.sequence:04d}"


def _contract_folio(c: Contract) -> str:
    return f"{c.prefix or 'CTR'}-{c.start_date.year}-{c.sequence:04d}"


def _ticket_folio(t: Ticket) -> str:
    year = t.created_at.year if t.created_at else date.today().year
    return f"{t.prefix or 'TCK'}-{year}-{t.sequence:04d}"


def _delivery_folio(d: Delivery) -> str:
    year = d.created_at.year if d.created_at else date.today().year
    return f"{d.prefix or 'ENT'}-{year}-{d.sequence:04d}"


def _next_sequence(ctx: ImportContext, model, folio: str) -> int:
    """Conserva el número del folio si está libre; si no, usa el siguiente."""
    match = FOLIO.fullmatch(folio.upper()) if folio else None
    wanted = int(match.group(2)) if match else None
    used = ctx.db.query(model.id).filter(model.tenant_id == ctx.tenant_id)
    if wanted and not used.filter(model.sequence == wanted).first():
        return wanted
    return (ctx.db.query(func.max(model.sequence)).filter(model.tenant_id == ctx.tenant_id).scalar() or 0) + 1


def _by_folio(items, folio_fn) -> dict:
    return {folio_fn(x).upper(): x for x in items}


def _product(ctx: ImportContext, code: str | None, *, required=False) -> Product | None:
    code = (code or "").strip().upper()
    if not code:
        if required:
            raise RowError("«Código de producto» es obligatorio.")
        return None
    product = ctx.db.query(Product).filter(Product.tenant_id == ctx.tenant_id, Product.sku == code).first()
    if not product:
        raise RowError(f"No existe el producto o servicio con código {code}.")
    return product


def _supplier(ctx: ImportContext, row: Row, *, rfc_col="proveedor_rfc", name_col="proveedor") -> Supplier:
    """El proveedor se busca por RFC y, si no se indica, por nombre exacto."""
    rfc = (row.values.get(rfc_col) or "").strip().upper()
    name = row.text(name_col, "Proveedor")
    query = ctx.db.query(Supplier).filter(Supplier.tenant_id == ctx.tenant_id)
    supplier = None
    if rfc:
        supplier = query.filter(func.upper(Supplier.tax_id) == rfc).first()
    if not supplier and name:
        supplier = query.filter(func.lower(Supplier.company_name) == name.lower()).first()
    if not supplier:
        raise RowError(f"No existe el proveedor {rfc or name or '(vacío)'}.")
    return supplier


def _accepted_quote(ctx: ImportContext, folio: str | None) -> Quote:
    folio = (folio or "").strip().upper()
    if not folio:
        raise RowError("«Folio de la cotización» es obligatorio.")
    quote = next((q for q in ctx.db.query(Quote).filter(Quote.tenant_id == ctx.tenant_id) if _quote_folio(q).upper() == folio), None)
    if not quote:
        raise RowError(f"No existe la cotización {folio}.")
    if quote.status != "accepted":
        raise RowError(f"La cotización {folio} no está aceptada.")
    return quote


def _line_errors(ctx: ImportContext, before: int) -> None:
    for err in ctx.errors[before:]:
        m = re.match(r"Fila (\d+): (.*)", err["message"])
        if m:
            err["row"], err["message"] = int(m.group(1)), m.group(2)


# ======================================================================= proveedores

SUPPLIER_COLUMNS = [
    ("empresa", "Empresa"), ("rfc", "RFC"), ("contacto", "Contacto"), ("email", "Correo"), ("telefono", "Teléfono"),
    ("sitio_web", "Sitio web"), ("direccion", "Dirección"), ("condiciones", "Condiciones de pago"),
    ("dias_credito", "Días de crédito"), ("dias_entrega", "Días de entrega"), ("moneda", "Moneda"),
    ("estado", "Estado"), ("notas", "Notas"),
]


def export_suppliers(db, tenant_id):
    for s in db.query(Supplier).filter(Supplier.tenant_id == tenant_id).order_by(Supplier.company_name):
        yield {
            "empresa": s.company_name, "rfc": s.tax_id or "", "contacto": s.contact_name or "", "email": s.email or "",
            "telefono": s.phone or "", "sitio_web": s.website or "", "direccion": s.address or "",
            "condiciones": TERMS.get(s.payment_terms, s.payment_terms), "dias_credito": s.credit_days or 0,
            "dias_entrega": "" if s.lead_time_days is None else s.lead_time_days, "moneda": s.currency,
            "estado": STATUSES.get(s.status, s.status), "notas": s.notes or "",
        }


def import_suppliers(ctx: ImportContext, filename: str, rows: list[Row]):
    db = ctx.db
    for row in rows:
        def action(row=row):
            name = row.text("empresa", "Empresa", required=True, min_len=2, max_len=120)
            rfc = (row.text("rfc", "RFC", max_len=20) or "").replace(" ", "").upper() or None
            query = db.query(Supplier).filter(Supplier.tenant_id == ctx.tenant_id)
            item = (query.filter(func.upper(Supplier.tax_id) == rfc).first() if rfc else None) or \
                query.filter(func.lower(Supplier.company_name) == name.lower()).first()
            email = (row.values.get("email") or "").strip().lower() or None
            if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                raise RowError("«Correo» no es válido.")
            terms = row.choice("condiciones", "Condiciones de pago", TERMS, item.payment_terms if item else "cash")
            values = dict(
                company_name=name, tax_id=rfc, contact_name=row.text("contacto", "Contacto", max_len=120), email=email,
                phone=row.text("telefono", "Teléfono", max_len=30), website=row.text("sitio_web", "Sitio web", max_len=255),
                address=row.long_text("direccion", "Dirección", 500), payment_terms=terms,
                credit_days=row.integer("dias_credito", "Días de crédito", default=0, min_value=0, max_value=365) if terms == "credit" else 0,
                lead_time_days=row.integer("dias_entrega", "Días de entrega", min_value=0, max_value=365),
                currency=row.currency("moneda", item.currency if item else ctx.currency),
                status=row.choice("estado", "Estado", STATUSES, item.status if item else "active"),
                notes=row.long_text("notas", "Notas", 1000),
            )
            if item:
                for key, value in values.items():
                    setattr(item, key, value)
                return "updated"
            db.add(Supplier(tenant_id=ctx.tenant_id, **values))
            return "created"
        ctx.run(filename, row, action)


SUPPLIER_PRICE_COLUMNS = [
    ("proveedor_rfc", "RFC del proveedor"), ("proveedor", "Proveedor"), ("producto_codigo", "Código de producto"),
    ("producto", "Producto"), ("clave_proveedor", "Clave del proveedor"), ("costo", "Costo"), ("moneda", "Moneda"),
    ("dias_entrega", "Días de entrega"), ("pedido_minimo", "Pedido mínimo"), ("notas", "Notas"),
]


def export_supplier_prices(db, tenant_id):
    rows = db.query(SupplierProduct).filter(SupplierProduct.tenant_id == tenant_id).all()
    rows.sort(key=lambda x: (x.supplier.company_name, x.product.name))
    for x in rows:
        yield {
            "proveedor_rfc": x.supplier.tax_id or "", "proveedor": x.supplier.company_name, "producto_codigo": x.product.sku,
            "producto": x.product.name, "clave_proveedor": x.supplier_sku or "", "costo": _fmt_decimal(x.cost),
            "moneda": x.currency, "dias_entrega": "" if x.lead_time_days is None else x.lead_time_days,
            "pedido_minimo": _fmt_decimal(x.min_order_quantity), "notas": x.notes or "",
        }


def import_supplier_prices(ctx: ImportContext, filename: str, rows: list[Row]):
    db = ctx.db
    for row in rows:
        def action(row=row):
            supplier = _supplier(ctx, row)
            product = _product(ctx, row.values.get("producto_codigo"), required=True)
            minimum = row.decimal("pedido_minimo", "Pedido mínimo", min_value=0)
            if minimum is not None and not allows_fractions(product) and not is_whole(minimum):
                raise RowError(fractional_message(product, minimum))
            values = dict(
                supplier_sku=row.text("clave_proveedor", "Clave del proveedor", max_len=60),
                cost=row.decimal("costo", "Costo", min_value=0) ,
                currency=row.currency("moneda", supplier.currency or ctx.currency),
                lead_time_days=row.integer("dias_entrega", "Días de entrega", min_value=0, max_value=365),
                min_order_quantity=minimum, notes=row.long_text("notas", "Notas", 500),
            )
            if values["cost"] is None:
                raise RowError("«Costo» es obligatorio.")
            item = db.query(SupplierProduct).filter(SupplierProduct.supplier_id == supplier.id,
                                                    SupplierProduct.product_id == product.id).first()
            if item:
                for key, value in values.items():
                    setattr(item, key, value)
                return "updated"
            db.add(SupplierProduct(tenant_id=ctx.tenant_id, supplier_id=supplier.id, product_id=product.id, **values))
            return "created"
        ctx.run(filename, row, action)


# ======================================================================= órdenes de compra

PO_COLUMNS = [
    ("folio", "Folio"), ("proveedor_rfc", "RFC del proveedor"), ("proveedor", "Proveedor"),
    ("cotizacion_folio", "Folio de la cotización"), ("responsable_email", "Correo del responsable"),
    ("fecha_emision", "Fecha de emisión"), ("entrega_esperada", "Entrega esperada"), ("moneda", "Moneda"),
    ("estado", "Estado"), ("notas", "Notas"), ("partida", "Partida"), ("producto_codigo", "Código de producto"),
    ("descripcion", "Descripción"), ("clave_proveedor", "Clave del proveedor"), ("cantidad", "Cantidad"),
    ("costo_unitario", "Costo unitario"), ("iva", "IVA %"), ("importe", "Importe"), ("recibido", "Recibido"),
    ("total", "Total"),
]


def export_purchase_orders(db, tenant_id):
    for o in db.query(PurchaseOrder).filter(PurchaseOrder.tenant_id == tenant_id).order_by(PurchaseOrder.sequence):
        for x in o.items:
            yield {
                "folio": _po_folio(o), "proveedor_rfc": o.supplier.tax_id or "", "proveedor": o.supplier.company_name,
                "cotizacion_folio": _quote_folio(o.quote) if o.quote else "", "responsable_email": o.owner.email if o.owner else "",
                "fecha_emision": o.issue_date.isoformat(), "entrega_esperada": o.expected_date.isoformat() if o.expected_date else "",
                "moneda": o.currency, "estado": PO_STATUSES.get(o.status, o.status), "notas": o.notes or "", "partida": x.position,
                "producto_codigo": x.product.sku if x.product else "", "descripcion": x.description,
                "clave_proveedor": x.supplier_sku or "", "cantidad": _fmt_decimal(x.quantity),
                "costo_unitario": _fmt_decimal(x.unit_cost), "iva": _fmt_decimal(x.tax_rate), "importe": _fmt_decimal(x.amount),
                "recibido": _fmt_decimal(x.received_quantity), "total": _fmt_decimal(o.total),
            }


def import_purchase_orders(ctx: ImportContext, filename: str, rows: list[Row]):
    """Crea o actualiza órdenes en BORRADOR. Una orden ya enviada, recibida o
    cancelada no se modifica desde el archivo (se omite)."""
    db = ctx.db
    groups: "OrderedDict[str, list[Row]]" = OrderedDict()
    for row in rows:
        folio = (row.values.get("folio") or "").strip().upper()
        if not folio:
            ctx.error(filename, row.number, "«Folio» es obligatorio (agrupa las partidas de una orden).")
            continue
        groups.setdefault(folio, []).append(row)
    existing = _by_folio(db.query(PurchaseOrder).filter(PurchaseOrder.tenant_id == ctx.tenant_id), _po_folio)

    for folio, group in groups.items():
        first = group[0]

        def action(first=first, folio=folio, group=group):
            item = existing.get(folio)
            if item and item.status != "draft":
                # Ya enviada, recibida o cancelada: no se toca (permite reimportar
                # una exportación completa sin errores).
                return None
            # Las órdenes nuevas entran como borrador sin importar el estado del
            # archivo: enviarlas y recibirlas se hace desde el sistema.
            first.choice("estado", "Estado", PO_STATUSES, "draft")
            supplier = _supplier(ctx, first)
            quote = _accepted_quote(ctx, first.values.get("cotizacion_folio")) if first.has("cotizacion_folio") else None
            owner = ctx.owner_by_email(first.text("responsable_email", "Correo del responsable"))
            issue = first.date("fecha_emision", "Fecha de emisión") or (item.issue_date if item else date.today())
            expected = first.date("entrega_esperada", "Entrega esperada")
            if expected and expected < issue:
                raise RowError("La entrega esperada no puede ser anterior a la emisión.")
            currency = first.currency("moneda", item.currency if item else (supplier.currency or ctx.currency))
            lines = []
            for position, row in enumerate(group, start=1):
                try:
                    product = _product(ctx, row.values.get("producto_codigo"))
                    description = row.text("descripcion", "Descripción", min_len=2, max_len=240) or (product.name if product else None)
                    if not description:
                        raise RowError("«Descripción» es obligatoria.")
                    quantity = row.decimal("cantidad", "Cantidad", default=Decimal("1"), positive=True)
                    if product and not allows_fractions(product) and not is_whole(quantity):
                        raise RowError(fractional_message(product, quantity))
                    cost = row.decimal("costo_unitario", "Costo unitario", min_value=0)
                    if cost is None:
                        offer = db.query(SupplierProduct).filter(SupplierProduct.supplier_id == supplier.id,
                                                                 SupplierProduct.product_id == product.id).first() if product else None
                        if not offer:
                            raise RowError("«Costo unitario» es obligatorio (el proveedor no tiene precio registrado).")
                        cost = offer.cost
                    tax = row.decimal("iva", "IVA %", default=product.tax_rate if product else Decimal("16"), min_value=0, max_value=100)
                except RowError as exc:
                    raise RowError(f"Fila {row.number}: {exc}")
                lines.append(PurchaseOrderItem(
                    product_id=product.id if product else None, position=position, description=description,
                    supplier_sku=row.text("clave_proveedor", "Clave del proveedor", max_len=60), quantity=quantity,
                    unit_cost=cost, tax_rate=tax, amount=(quantity * cost).quantize(MONEY), received_quantity=Decimal("0"),
                ))
            if len(lines) > 100:
                raise RowError("Una orden admite máximo 100 partidas.")
            subtotal = sum((x.amount for x in lines), Decimal("0")).quantize(MONEY)
            tax_total = sum((x.amount * x.tax_rate / 100 for x in lines), Decimal("0")).quantize(MONEY)
            values = dict(
                supplier_id=supplier.id, quote_id=quote.id if quote else None, owner_user_id=owner.id, issue_date=issue,
                expected_date=expected, currency=currency, payment_terms=supplier.payment_terms, credit_days=supplier.credit_days or 0,
                subtotal=subtotal, tax=tax_total, total=subtotal + tax_total, status="draft",
                notes=first.long_text("notas", "Notas", 1000),
            )
            if item:
                for key, value in values.items():
                    setattr(item, key, value)
                item.items = lines
                return "updated"
            order = PurchaseOrder(tenant_id=ctx.tenant_id, sequence=_next_sequence(ctx, PurchaseOrder, folio), prefix="OC", **values)
            order.items = lines
            db.add(order)
            return "created"

        before = len(ctx.errors)
        ctx.run(filename, first, action)
        _line_errors(ctx, before)


# ======================================================================= pagos a proveedores y cobros

PAYMENT_COLUMNS = [
    ("folio", "Folio"), ("fecha", "Fecha"), ("monto", "Monto"), ("moneda", "Moneda"), ("metodo", "Método"),
    ("referencia", "Referencia"), ("notas", "Notas"), ("estado", "Estado"), ("motivo_anulacion", "Motivo de anulación"),
]
CLIENT_PAYMENT_COLUMNS = [PAYMENT_COLUMNS[0], ("cliente", "Cliente"), *PAYMENT_COLUMNS[1:]]
SUPPLIER_PAYMENT_COLUMNS = [PAYMENT_COLUMNS[0], ("proveedor", "Proveedor"), *PAYMENT_COLUMNS[1:]]


def _payment_row(p, folio: str, party_key: str, party: str) -> dict:
    return {
        "folio": folio, party_key: party, "fecha": p.payment_date.isoformat(), "monto": _fmt_decimal(p.amount),
        "moneda": p.currency, "metodo": METHODS.get(p.method, p.method), "referencia": p.reference or "",
        "notas": p.notes or "", "estado": "Anulado" if p.status == "voided" else "Aplicado",
        "motivo_anulacion": p.void_reason or "",
    }


def export_supplier_payments(db, tenant_id):
    rows = db.query(SupplierPayment).filter(SupplierPayment.tenant_id == tenant_id).order_by(SupplierPayment.payment_date)
    for p in rows:
        yield _payment_row(p, _po_folio(p.purchase_order), "proveedor", p.supplier.company_name)


def export_client_payments(db, tenant_id):
    rows = db.query(ClientPayment).filter(ClientPayment.tenant_id == tenant_id).order_by(ClientPayment.payment_date)
    for p in rows:
        yield _payment_row(p, _quote_folio(p.quote), "cliente", p.client.company_name)


def _payment_fields(row: Row) -> tuple[date, Decimal, str, str | None, str | None]:
    if (row.values.get("estado") or "").strip() and row.choice("estado", "Estado", {"applied": "Aplicado", "voided": "Anulado"}) == "voided":
        raise RowError("Los pagos anulados no se importan (solo se exportan para el historial).")
    when = row.date("fecha", "Fecha", required=True)
    if when > date.today():
        raise RowError("«Fecha» no puede ser futura.")
    amount = row.decimal("monto", "Monto", positive=True)
    if amount is None:
        raise RowError("«Monto» es obligatorio.")
    method = row.choice("metodo", "Método", METHODS, "transfer")
    return when, amount, method, row.text("referencia", "Referencia", max_len=120), row.long_text("notas", "Notas", 1000)


def _duplicate(query, model, when, amount, reference) -> bool:
    query = query.filter(model.status == "applied")
    if reference:
        return query.filter(func.lower(model.reference) == reference.lower()).first() is not None
    return query.filter(model.payment_date == when, model.amount == amount).first() is not None


def import_supplier_payments(ctx: ImportContext, filename: str, rows: list[Row]):
    db = ctx.db
    orders = _by_folio(db.query(PurchaseOrder).filter(PurchaseOrder.tenant_id == ctx.tenant_id), _po_folio)
    for row in rows:
        def action(row=row):
            folio = (row.values.get("folio") or "").strip().upper()
            order = orders.get(folio)
            if not order:
                raise RowError(f"No existe la orden de compra {folio or '(vacío)'}.")
            if order.status in payables.NOT_PAYABLE:
                raise RowError(f"La orden {folio} es borrador o está cancelada; no se le registran pagos.")
            when, amount, method, reference, notes = _payment_fields(row)
            if row.currency("moneda", order.currency) != order.currency:
                raise RowError(f"La orden está en {order.currency}.")
            base = db.query(SupplierPayment).filter(SupplierPayment.purchase_order_id == order.id)
            if _duplicate(base, SupplierPayment, when, amount, reference):
                return None
            db.flush()
            db.refresh(order)
            if amount > payables.balance(order):
                raise RowError(f"El monto excede el saldo de la orden (${payables.balance(order):,.2f}).")
            db.add(SupplierPayment(tenant_id=ctx.tenant_id, purchase_order_id=order.id, supplier_id=order.supplier_id,
                                   payment_date=when, amount=amount, currency=order.currency, method=method,
                                   reference=reference, notes=notes, status="applied"))
            return "created"
        ctx.run(filename, row, action)


def import_client_payments(ctx: ImportContext, filename: str, rows: list[Row]):
    db = ctx.db
    for row in rows:
        def action(row=row):
            quote = _accepted_quote(ctx, row.values.get("folio"))
            when, amount, method, reference, notes = _payment_fields(row)
            if row.currency("moneda", quote.currency) != quote.currency:
                raise RowError(f"La venta está en {quote.currency}.")
            base = db.query(ClientPayment).filter(ClientPayment.quote_id == quote.id)
            if _duplicate(base, ClientPayment, when, amount, reference):
                return None
            db.flush()
            payments = base.all()
            if amount > receivables.balance(quote, payments):
                raise RowError(f"El monto excede el saldo de la venta (${receivables.balance(quote, payments):,.2f}).")
            db.add(ClientPayment(tenant_id=ctx.tenant_id, quote_id=quote.id, client_id=quote.client_id, payment_date=when,
                                 amount=amount, currency=quote.currency, method=method, reference=reference, notes=notes,
                                 status="applied"))
            return "created"
        ctx.run(filename, row, action)


# ======================================================================= gastos de operación

EXPENSE_COLUMNS = [
    ("folio", "Folio de la cotización"), ("cliente", "Cliente"), ("fecha", "Fecha"), ("tipo", "Tipo"),
    ("concepto", "Concepto"), ("monto", "Monto"), ("moneda", "Moneda"), ("referencia", "Referencia"), ("notas", "Notas"),
]


def export_expenses(db, tenant_id):
    for e in db.query(OperationExpense).filter(OperationExpense.tenant_id == tenant_id).order_by(OperationExpense.expense_date):
        yield {
            "folio": _quote_folio(e.quote), "cliente": e.quote.client.company_name, "fecha": e.expense_date.isoformat(),
            "tipo": EXPENSE_CATEGORIES.get(e.category, e.category), "concepto": e.description, "monto": _fmt_decimal(e.amount),
            "moneda": e.currency, "referencia": e.reference or "", "notas": e.notes or "",
        }


def import_expenses(ctx: ImportContext, filename: str, rows: list[Row]):
    db = ctx.db
    for row in rows:
        def action(row=row):
            quote = _accepted_quote(ctx, row.values.get("folio"))
            when = row.date("fecha", "Fecha", required=True)
            description = row.text("concepto", "Concepto", required=True, min_len=2, max_len=200)
            amount = row.decimal("monto", "Monto", positive=True)
            if amount is None:
                raise RowError("«Monto» es obligatorio.")
            exists = db.query(OperationExpense.id).filter(
                OperationExpense.quote_id == quote.id, OperationExpense.expense_date == when,
                OperationExpense.amount == amount, func.lower(OperationExpense.description) == description.lower(),
            ).first()
            if exists:
                return None
            db.add(OperationExpense(
                tenant_id=ctx.tenant_id, quote_id=quote.id, expense_date=when,
                category=row.choice("tipo", "Tipo", EXPENSE_CATEGORIES, "other"), description=description, amount=amount,
                currency=row.currency("moneda", quote.currency), reference=row.text("referencia", "Referencia", max_len=120),
                notes=row.long_text("notas", "Notas", 1000),
            ))
            return "created"
        ctx.run(filename, row, action)


# ======================================================================= inventario

STOCK_COLUMNS = [
    ("producto_codigo", "Código de producto"), ("producto", "Producto"), ("existencia", "Existencia"),
    ("minimo", "Existencia mínima"), ("costo_promedio", "Costo promedio"), ("moneda", "Moneda"), ("valor", "Valor"),
]


def export_stock(db, tenant_id):
    for p in db.query(Product).filter(Product.tenant_id == tenant_id, Product.item_type == "product").order_by(Product.name):
        yield {
            "producto_codigo": p.sku, "producto": p.name, "existencia": _fmt_decimal(p.stock_quantity),
            "minimo": _fmt_decimal(p.min_stock), "costo_promedio": _fmt_decimal(p.average_cost),
            "moneda": p.cost_currency or "", "valor": _fmt_decimal(inventory.stock_value(p)),
        }


def import_stock(ctx: ImportContext, filename: str, rows: list[Row]):
    """Carga inicial o conteo físico: fija la existencia mínima y, si la
    existencia indicada es distinta a la registrada, crea un ajuste por conteo
    (queda en el kárdex). El costo se usa si el producto aún no tiene costo."""
    db = ctx.db
    for row in rows:
        def action(row=row):
            product = _product(ctx, row.values.get("producto_codigo"), required=True)
            if not inventory.tracks_stock(product):
                raise RowError(f"«{product.name}» es un servicio: no lleva inventario.")
            changed = False
            minimum = row.decimal("minimo", "Existencia mínima", min_value=0)
            if minimum is not None:
                if not allows_fractions(product) and not is_whole(minimum):
                    raise RowError(fractional_message(product, minimum))
                if minimum != product.min_stock:
                    product.min_stock = minimum
                    changed = True
            counted = row.decimal("existencia", "Existencia", min_value=0)
            if counted is not None and counted != product.stock_quantity:
                cost = row.decimal("costo_promedio", "Costo promedio", min_value=0)
                delta = counted - product.stock_quantity
                use_cost = delta > 0 and cost is not None
                inventory.apply_movement(
                    db, product, delta, movement_type="adjustment", source="count", tenant_id=ctx.tenant_id,
                    user_id=ctx.user.id, movement_date=payables.local_today(),
                    unit_cost=cost if use_cost else None,
                    currency=row.currency("moneda", product.cost_currency or product.currency) if use_cost else None,
                    reference="Importación CSV", notes="Ajuste por conteo importado desde CSV",
                )
                changed = True
            return "updated" if changed else None
        try:
            ctx.run(filename, row, action)
        except Exception as exc:  # apply_movement lanza HTTPException con su detalle
            detail = getattr(exc, "detail", None)
            message = detail.get("message") if isinstance(detail, dict) else None
            ctx.error(filename, row.number, message or "No fue posible ajustar la existencia.")


MOVEMENT_COLUMNS = [
    ("fecha", "Fecha"), ("producto_codigo", "Código de producto"), ("producto", "Producto"), ("tipo", "Tipo"),
    ("origen", "Origen"), ("cantidad", "Cantidad"), ("saldo", "Saldo"), ("costo_unitario", "Costo unitario"),
    ("moneda", "Moneda"), ("referencia", "Referencia"), ("usuario", "Usuario"), ("notas", "Notas"),
]


def export_movements(db, tenant_id):
    rows = db.query(InventoryMovement).filter(InventoryMovement.tenant_id == tenant_id).order_by(
        InventoryMovement.movement_date, InventoryMovement.created_at)
    for m in rows:
        yield {
            "fecha": m.movement_date.isoformat(), "producto_codigo": m.product.sku, "producto": m.product.name,
            "tipo": MOVEMENT_TYPES.get(m.movement_type, m.movement_type), "origen": MOVEMENT_SOURCES.get(m.source, m.source),
            "cantidad": _fmt_decimal(m.quantity), "saldo": _fmt_decimal(m.balance_after),
            "costo_unitario": _fmt_decimal(m.unit_cost), "moneda": m.currency or "", "referencia": m.reference or "",
            "usuario": (m.user.email if m.user else ""), "notas": m.notes or "",
        }


DELIVERY_COLUMNS = [
    ("folio", "Folio"), ("cotizacion_folio", "Folio de la cotización"), ("cliente", "Cliente"), ("responsable", "Responsable"),
    ("fecha_programada", "Fecha programada"), ("estado", "Estado"), ("entregada", "Entregada"), ("recibio", "Recibió"),
    ("direccion", "Dirección"), ("partida", "Partida"), ("cantidad", "Cantidad"), ("evidencias", "Evidencias"),
]


def export_deliveries(db, tenant_id):
    for d in db.query(Delivery).filter(Delivery.tenant_id == tenant_id).order_by(Delivery.sequence):
        for item in d.items:
            yield {
                "folio": _delivery_folio(d), "cotizacion_folio": _quote_folio(d.quote), "cliente": d.client.company_name,
                "responsable": d.owner.email if d.owner else "", "fecha_programada": d.scheduled_date.isoformat(),
                "estado": DELIVERY_STATUSES.get(d.status, d.status), "entregada": _fmt_dt(d.delivered_at),
                "recibio": d.received_by or "", "direccion": d.address or "", "partida": item.description,
                "cantidad": _fmt_decimal(item.quantity), "evidencias": len(d.evidences),
            }


COMMISSION_COLUMNS = [
    ("fecha_pago", "Fecha de pago"), ("cotizacion_folio", "Folio de la cotización"), ("cliente", "Cliente"),
    ("vendedor", "Vendedor"), ("base", "Base"), ("monto_base", "Monto base"), ("porcentaje", "Porcentaje"),
    ("comision", "Comisión"), ("moneda", "Moneda"), ("referencia", "Referencia"), ("estado", "Estado"),
    ("motivo_anulacion", "Motivo de anulación"),
]


def export_commissions(db, tenant_id):
    rows = db.query(CommissionPayment).filter(CommissionPayment.tenant_id == tenant_id).order_by(CommissionPayment.paid_date)
    for c in rows:
        yield {
            "fecha_pago": c.paid_date.isoformat(), "cotizacion_folio": _quote_folio(c.quote), "cliente": c.quote.client.company_name,
            "vendedor": c.user.email, "base": "Utilidad" if c.basis == "profit" else "Venta",
            "monto_base": _fmt_decimal(c.base_amount), "porcentaje": _fmt_decimal(c.rate), "comision": _fmt_decimal(c.amount),
            "moneda": c.currency, "referencia": c.reference or "", "estado": "Anulada" if c.status == "voided" else "Liquidada",
            "motivo_anulacion": c.void_reason or "",
        }


# ======================================================================= prospectos

LEAD_COLUMNS = [
    ("nombre", "Nombre"), ("empresa", "Empresa"), ("email", "Correo"), ("telefono", "Teléfono"), ("puesto", "Puesto"),
    ("origen", "Origen"), ("etapa", "Etapa"), ("estado", "Estado"), ("responsable_email", "Correo del responsable"),
    ("monto_estimado", "Monto estimado"), ("moneda", "Moneda"), ("motivo_descarte", "Motivo de descarte"),
    ("notas", "Notas"), ("registrado", "Registrado"),
]


def export_leads(db, tenant_id):
    for x in db.query(Lead).filter(Lead.tenant_id == tenant_id).order_by(Lead.created_at):
        yield {
            "nombre": x.full_name, "empresa": x.company_name or "", "email": x.email or "", "telefono": x.phone or "",
            "puesto": x.job_title or "", "origen": LEAD_SOURCES.get(x.source, x.source),
            "etapa": x.stage.name if x.stage else "", "estado": LEAD_STATUSES.get(x.status, x.status),
            "responsable_email": x.owner.email if x.owner else "", "monto_estimado": _fmt_decimal(x.estimated_amount),
            "moneda": x.currency, "motivo_descarte": x.discard_reason or "", "notas": x.notes or "",
            "registrado": _fmt_dt(x.created_at),
        }


def import_leads(ctx: ImportContext, filename: str, rows: list[Row]):
    """Se identifican por correo; sin correo, por nombre y empresa.

    La etapa se indica por su nombre (una etapa abierta del pipeline de
    prospectos); sin etapa, los nuevos entran en la primera. Con estado
    «Descartado» (y motivo) pasan a la etapa de descarte. Un prospecto ya
    convertido no se modifica: la conversión se hace desde el sistema."""
    from app.services.pipelines import LEAD_STATUS_BY_STAGE_TYPE, lead_closing_stage, lead_stages, leads_pipeline

    db = ctx.db
    pipeline = leads_pipeline(db, ctx.tenant_id)
    stages = lead_stages(db, pipeline)
    open_stages = [x for x in stages if x.stage_type == "normal"]
    for row in rows:
        def action(row=row):
            name = row.text("nombre", "Nombre", required=True, min_len=2, max_len=120)
            company = row.text("empresa", "Empresa", max_len=120)
            email = (row.values.get("email") or "").strip().lower() or None
            if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                raise RowError("«Correo» no es válido.")
            query = db.query(Lead).filter(Lead.tenant_id == ctx.tenant_id)
            item = query.filter(func.lower(Lead.email) == email).first() if email else query.filter(
                func.lower(Lead.full_name) == name.lower(),
                func.lower(func.coalesce(Lead.company_name, "")) == (company or "").lower(),
            ).first()
            if item and item.status == "converted":
                return None
            status = row.choice("estado", "Estado", LEAD_STATUSES, item.status if item else "open")
            if status == "converted":
                raise RowError("El estado «Convertido» se asigna al convertir el prospecto desde el sistema.")
            reason = row.text("motivo_descarte", "Motivo de descarte", max_len=300)
            if status == "discarded":
                if not reason:
                    raise RowError("Un prospecto descartado necesita «Motivo de descarte».")
                stage = lead_closing_stage(db, pipeline, "lost")
            else:
                wanted = (row.text("etapa", "Etapa") or "").lower()
                stage = next((x for x in open_stages if x.name.lower() == wanted), None) if wanted else None
                if wanted and not stage:
                    raise RowError(f"No existe la etapa «{row.text('etapa', 'Etapa')}». Usa: {', '.join(x.name for x in open_stages)}.")
                if not stage:
                    stage = item.stage if item and item.stage and item.stage.stage_type == "normal" else (open_stages[0] if open_stages else None)
                if not stage:
                    raise RowError("El pipeline de prospectos no tiene etapas abiertas.")
            values = dict(
                full_name=name, company_name=company, email=email, phone=row.text("telefono", "Teléfono", max_len=30),
                job_title=row.text("puesto", "Puesto", max_len=120),
                source=row.choice("origen", "Origen", LEAD_SOURCES, item.source if item else "other"),
                stage_id=stage.id, status=LEAD_STATUS_BY_STAGE_TYPE[stage.stage_type],
                owner_user_id=ctx.owner_by_email(row.text("responsable_email", "Correo del responsable")).id
                if row.has("responsable_email") or not item else item.owner_user_id,
                estimated_amount=row.decimal("monto_estimado", "Monto estimado", min_value=0),
                currency=row.currency("moneda", item.currency if item else ctx.currency),
                discard_reason=reason if status == "discarded" else None, notes=row.long_text("notas", "Notas", 2000),
            )
            if item:
                for key, value in values.items():
                    setattr(item, key, value)
                return "updated"
            db.add(Lead(tenant_id=ctx.tenant_id, **values))
            return "created"
        ctx.run(filename, row, action)


# ======================================================================= contratos

CONTRACT_COLUMNS = [
    ("folio", "Folio"), ("cliente_email", "Correo del cliente"), ("cliente", "Cliente"),
    ("cotizacion_folio", "Folio de la cotización"), ("responsable_email", "Correo del responsable"), ("titulo", "Título"),
    ("inicio", "Inicio"), ("fin", "Fin"), ("monto", "Monto sin IVA"), ("moneda", "Moneda"), ("facturacion", "Facturación"),
    ("aviso_dias", "Aviso de renovación (días)"), ("renovacion_automatica", "Renovación automática"),
    ("estado", "Estado"), ("motivo_cancelacion", "Motivo de cancelación"), ("terminos", "Términos"),
]


def export_contracts(db, tenant_id):
    for c in db.query(Contract).filter(Contract.tenant_id == tenant_id).order_by(Contract.sequence):
        yield {
            "folio": _contract_folio(c), "cliente_email": c.client.email, "cliente": c.client.company_name,
            "cotizacion_folio": _quote_folio(c.quote) if c.quote else "", "responsable_email": c.owner.email if c.owner else "",
            "titulo": c.title, "inicio": c.start_date.isoformat(), "fin": c.end_date.isoformat(), "monto": _fmt_decimal(c.amount),
            "moneda": c.currency, "facturacion": BILLING.get(c.billing_frequency, c.billing_frequency),
            "aviso_dias": c.renewal_notice_days, "renovacion_automatica": yes_no(c.auto_renew),
            "estado": CONTRACT_STATUSES.get(c.status, c.status), "motivo_cancelacion": c.cancel_reason or "", "terminos": c.terms or "",
        }


def import_contracts(ctx: ImportContext, filename: str, rows: list[Row]):
    db = ctx.db
    existing = _by_folio(db.query(Contract).filter(Contract.tenant_id == ctx.tenant_id), _contract_folio)
    for row in rows:
        def action(row=row):
            folio = (row.values.get("folio") or "").strip().upper()
            item = existing.get(folio) if folio else None
            if item and item.status != "active":
                raise RowError(f"El contrato {folio} ya no está vigente; no se modifica.")
            status = row.choice("estado", "Estado", CONTRACT_STATUSES, "active")
            if status == "renewed":
                raise RowError("El estado «Renovado» se asigna al completar la renovación desde el sistema.")
            client = ctx.client_by_email(row.text("cliente_email", "Correo del cliente"))
            quote = _accepted_quote(ctx, row.values.get("cotizacion_folio")) if row.has("cotizacion_folio") else None
            if quote and quote.client_id != client.id:
                raise RowError("La cotización es de otro cliente.")
            start = row.date("inicio", "Inicio", required=True)
            end = row.date("fin", "Fin", required=True)
            if end < start:
                raise RowError("«Fin» no puede ser anterior a «Inicio».")
            reason = row.text("motivo_cancelacion", "Motivo de cancelación", max_len=300)
            if status == "cancelled" and not reason:
                raise RowError("Un contrato cancelado necesita «Motivo de cancelación».")
            values = dict(
                client_id=client.id, quote_id=quote.id if quote else None,
                owner_user_id=ctx.owner_by_email(row.text("responsable_email", "Correo del responsable")).id,
                title=row.text("titulo", "Título", required=True, min_len=2, max_len=160), start_date=start, end_date=end,
                amount=row.decimal("monto", "Monto sin IVA", default=Decimal("0"), min_value=0),
                currency=row.currency("moneda", quote.currency if quote else ctx.currency),
                billing_frequency=row.choice("facturacion", "Facturación", BILLING, "one_time"),
                renewal_notice_days=row.integer("aviso_dias", "Aviso de renovación (días)", default=30, min_value=0, max_value=365),
                auto_renew=row.boolean("renovacion_automatica", "Renovación automática", False), status=status,
                cancel_reason=reason if status == "cancelled" else None, terms=row.long_text("terminos", "Términos", 10000),
            )
            if item:
                for key, value in values.items():
                    setattr(item, key, value)
                return "updated"
            db.add(Contract(tenant_id=ctx.tenant_id, sequence=_next_sequence(ctx, Contract, folio), prefix="CTR", **values))
            return "created"
        ctx.run(filename, row, action)


# ======================================================================= tickets

TICKET_COLUMNS = [
    ("folio", "Folio"), ("cliente_email", "Correo del cliente"), ("cliente", "Cliente"),
    ("contrato_folio", "Folio del contrato"), ("titulo", "Título"), ("descripcion", "Descripción"),
    ("categoria", "Categoría"), ("prioridad", "Prioridad"), ("estado", "Estado"),
    ("responsable_email", "Correo del responsable"), ("fecha_limite", "Fecha límite"), ("creado", "Creado"),
    ("resuelto", "Resuelto"), ("comentarios", "Comentarios"),
]


def export_tickets(db, tenant_id):
    for t in db.query(Ticket).filter(Ticket.tenant_id == tenant_id).order_by(Ticket.sequence):
        yield {
            "folio": _ticket_folio(t), "cliente_email": t.client.email, "cliente": t.client.company_name,
            "contrato_folio": _contract_folio(t.contract) if t.contract else "", "titulo": t.title,
            "descripcion": t.description or "", "categoria": TICKET_CATEGORIES.get(t.category, t.category),
            "prioridad": TICKET_PRIORITIES.get(t.priority, t.priority), "estado": TICKET_STATUSES.get(t.status, t.status),
            "responsable_email": t.assignee.email if t.assignee else "", "fecha_limite": t.due_date.isoformat() if t.due_date else "",
            "creado": _fmt_dt(t.created_at), "resuelto": _fmt_dt(t.resolved_at),
            "comentarios": len([c for c in t.comments if c.status_change != "assignment"]),
        }


def import_tickets(ctx: ImportContext, filename: str, rows: list[Row]):
    db = ctx.db
    existing = _by_folio(db.query(Ticket).filter(Ticket.tenant_id == ctx.tenant_id), _ticket_folio)
    contracts = _by_folio(db.query(Contract).filter(Contract.tenant_id == ctx.tenant_id), _contract_folio)
    for row in rows:
        def action(row=row):
            folio = (row.values.get("folio") or "").strip().upper()
            item = existing.get(folio) if folio else None
            client = ctx.client_by_email(row.text("cliente_email", "Correo del cliente"))
            contract = None
            if row.has("contrato_folio"):
                contract = contracts.get(row.values["contrato_folio"].strip().upper())
                if not contract or contract.client_id != client.id:
                    raise RowError("El contrato no existe o es de otro cliente.")
            status = row.choice("estado", "Estado", TICKET_STATUSES, item.status if item else "open")
            assignee = ctx.owner_by_email(row.text("responsable_email", "Correo del responsable")) if row.has("responsable_email") else None
            values = dict(
                client_id=client.id, contract_id=contract.id if contract else None,
                title=row.text("titulo", "Título", required=True, min_len=3, max_len=160),
                description=row.long_text("descripcion", "Descripción", 10000),
                category=row.choice("categoria", "Categoría", TICKET_CATEGORIES, item.category if item else "support"),
                priority=row.choice("prioridad", "Prioridad", TICKET_PRIORITIES, item.priority if item else "normal"),
                status=status, assignee_user_id=assignee.id if assignee else None,
                due_date=row.date("fecha_limite", "Fecha límite"),
            )
            now = datetime.now(timezone.utc)
            if status in ("resolved", "closed"):
                values["resolved_at"] = (item.resolved_at if item and item.resolved_at else now)
            if status == "closed":
                values["closed_at"] = (item.closed_at if item and item.closed_at else now)
            if item:
                for key, value in values.items():
                    setattr(item, key, value)
                return "updated"
            db.add(Ticket(tenant_id=ctx.tenant_id, sequence=_next_sequence(ctx, Ticket, folio), prefix="TCK",
                          reporter_user_id=ctx.user.id, **values))
            return "created"
        ctx.run(filename, row, action)


# ======================================================================= registro

NEW_ENTITIES = [
    Entity("suppliers", "proveedores.csv", "Proveedores", SUPPLIER_COLUMNS, ("empresa",), "suppliers.view",
           ("suppliers.create", "suppliers.update"), export_suppliers, import_suppliers),
    Entity("supplier_prices", "precios_de_proveedores.csv", "Precios de proveedores", SUPPLIER_PRICE_COLUMNS,
           ("producto_codigo", "costo"), "suppliers.view", ("suppliers.update",), export_supplier_prices, import_supplier_prices),
    Entity("purchase_orders", "ordenes_de_compra.csv", "Órdenes de compra", PO_COLUMNS, ("folio", "descripcion"),
           "purchase_orders.view", ("purchase_orders.create", "purchase_orders.update"), export_purchase_orders, import_purchase_orders),
    Entity("supplier_payments", "pagos_a_proveedores.csv", "Pagos a proveedores", SUPPLIER_PAYMENT_COLUMNS,
           ("folio", "fecha", "monto"), "payments.view", ("payments.create",), export_supplier_payments, import_supplier_payments),
    Entity("stock", "existencias.csv", "Existencias de inventario", STOCK_COLUMNS, ("producto_codigo",), "inventory.view",
           ("inventory.adjust",), export_stock, import_stock),
    Entity("leads", "prospectos.csv", "Prospectos", LEAD_COLUMNS, ("nombre",), "leads.view",
           ("leads.create", "leads.update"), export_leads, import_leads),
    Entity("contracts", "contratos.csv", "Contratos", CONTRACT_COLUMNS, ("cliente_email", "titulo", "inicio", "fin"),
           "contracts.view", ("contracts.create", "contracts.update"), export_contracts, import_contracts),
    Entity("tickets", "tickets.csv", "Tickets de soporte", TICKET_COLUMNS, ("cliente_email", "titulo"), "tickets.view",
           ("tickets.create", "tickets.update"), export_tickets, import_tickets),
    Entity("client_payments", "cobros_de_clientes.csv", "Cobros de clientes", CLIENT_PAYMENT_COLUMNS,
           ("folio", "fecha", "monto"), "collections.view", ("collections.create",), export_client_payments, import_client_payments),
    Entity("expenses", "gastos_de_operacion.csv", "Gastos de operación", EXPENSE_COLUMNS, ("folio", "fecha", "concepto", "monto"),
           "profitability.view", ("expenses.manage",), export_expenses, import_expenses),
    # Solo exportación: el sistema los genera.
    Entity("deliveries", "entregas.csv", "Entregas", DELIVERY_COLUMNS, (), "deliveries.view", (), export_deliveries, None),
    Entity("inventory_movements", "kardex_de_inventario.csv", "Kárdex de inventario", MOVEMENT_COLUMNS, (),
           "inventory.view", (), export_movements, None),
    Entity("commissions", "comisiones_liquidadas.csv", "Comisiones liquidadas", COMMISSION_COLUMNS, (),
           "profitability.view", (), export_commissions, None),
]
