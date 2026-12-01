import io
import logging
import uuid
from html import escape
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import record_event
from app.core.config import settings
from app.core.database import get_db
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder, PurchaseOrderItem
from app.models.quote import Quote, QuoteItem
from app.models.supplier import Supplier, SupplierProduct
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.purchase_order import (
    SendPurchaseOrderEmailRequest,
    GenerateFromQuoteResponse,
    PurchaseOrderItemRequest,
    PurchaseOrderItemResponse,
    PurchaseOrderResponse,
    ReceivePurchaseOrderRequest,
    SavePurchaseOrderRequest,
    UpdatePurchaseOrderStatusRequest,
    calculate_totals,
    line_amount,
)
from app.security.permissions import require_permission
from app.services.audit_report import resolve_timezone
from app.services.quantities import allows_fractions, ensure_quantity_allowed
from app.services import inventory, payables
from app.services.email import EmailAddress, EmailAttachment, EmailService, get_email_service

router = APIRouter()
logger = logging.getLogger("flowdesk.purchase_orders")
# Zona horaria para "hoy" si el navegador no envía la suya (igual que cotizaciones).
DEFAULT_TIMEZONE = "America/Mexico_City"

STATUS_LABELS = {
    "draft": "BORRADOR",
    "sent": "ENVIADA",
    "partial": "RECIBIDA PARCIAL",
    "received": "RECIBIDA",
    "cancelled": "CANCELADA",
}
PAYMENT_LABELS = {"cash": "Contado", "advance": "Anticipo"}


# --- Utilidades ---------------------------------------------------------------

def _uuid(value: str, detail: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, detail) from exc


def _get(order_id: uuid.UUID, tenant_id, db: Session) -> PurchaseOrder:
    order = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == order_id, PurchaseOrder.tenant_id == tenant_id)
        .first()
    )
    if not order:
        raise HTTPException(404, "Purchase order not found")
    return order


def _quote_folio(quote: Quote | None) -> str | None:
    if not quote:
        return None
    return f"{quote.prefix or 'COT'}-{quote.issue_date.year}-{quote.sequence:04d}"


def _serialize(order: PurchaseOrder) -> PurchaseOrderResponse:
    owner = order.owner
    return PurchaseOrderResponse(
        id=str(order.id),
        folio=f"{order.prefix or 'OC'}-{order.issue_date.year}-{order.sequence:04d}",
        supplier_id=str(order.supplier_id),
        supplier_name=order.supplier.company_name,
        supplier_email=order.supplier.email,
        supplier_contact=order.supplier.contact_name,
        quote_id=str(order.quote_id) if order.quote_id else None,
        quote_folio=_quote_folio(order.quote),
        client_name=order.quote.client.company_name if order.quote else None,
        owner_user_id=str(order.owner_user_id),
        owner_name=owner.full_name or owner.email,
        issue_date=order.issue_date,
        expected_date=order.expected_date,
        currency=order.currency,
        payment_terms=order.payment_terms,
        credit_days=order.credit_days,
        subtotal=order.subtotal,
        tax=order.tax,
        total=order.total,
        status=order.status,
        notes=order.notes,
        due_date=payables.due_date(order),
        paid_amount=payables.paid_amount(order),
        balance=payables.balance(order),
        payment_status=payables.payment_status(order),
        days_overdue=payables.days_overdue(order, payables.local_today()),
        items=[
            PurchaseOrderItemResponse(
                id=str(x.id),
                product_id=str(x.product_id) if x.product_id else None,
                product_sku=x.product.sku if x.product else None,
                quote_item_id=str(x.quote_item_id) if x.quote_item_id else None,
                position=x.position,
                description=x.description,
                supplier_sku=x.supplier_sku,
                quantity=x.quantity,
                unit_cost=x.unit_cost,
                tax_rate=x.tax_rate,
                amount=x.amount,
                received_quantity=x.received_quantity,
                allows_fractions=allows_fractions(x.product),
                pending_quantity=max(x.quantity - x.received_quantity, Decimal("0")),
            )
            for x in order.items
        ],
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


def _supplier(db: Session, tenant_id, supplier_id: str, *, current_id=None) -> Supplier:
    supplier = (
        db.query(Supplier)
        .filter(Supplier.id == _uuid(supplier_id, "Invalid supplier"), Supplier.tenant_id == tenant_id)
        .first()
    )
    if not supplier:
        raise HTTPException(404, "Supplier not found")
    # Un proveedor inactivo no recibe órdenes nuevas (sí conserva la que ya tenía).
    if supplier.status != "active" and supplier.id != current_id:
        raise HTTPException(409, "Supplier is inactive")
    return supplier


def _quote(db: Session, tenant_id, quote_id: str | None) -> Quote | None:
    if not quote_id:
        return None
    quote = (
        db.query(Quote)
        .filter(Quote.id == _uuid(quote_id, "Invalid quote"), Quote.tenant_id == tenant_id)
        .first()
    )
    if not quote:
        raise HTTPException(404, "Quote not found")
    if quote.status != "accepted":
        raise HTTPException(409, "Only accepted quotes can originate purchase orders")
    return quote


def _build_items(
    db: Session, tenant_id, items: list[PurchaseOrderItemRequest], quote: Quote | None
) -> list[PurchaseOrderItem]:
    quote_item_ids = {x.id for x in quote.items} if quote else set()
    result = []
    for position, x in enumerate(items, 1):
        product_id = None
        if x.product_id:
            product_id = _uuid(x.product_id, "Invalid product")
            product = db.query(Product).filter(Product.id == product_id, Product.tenant_id == tenant_id).first()
            if not product:
                raise HTTPException(404, "Product not found")
            ensure_quantity_allowed(product, x.quantity)
        quote_item_id = None
        if x.quote_item_id:
            quote_item_id = _uuid(x.quote_item_id, "Invalid quote item")
            # Solo partidas de la cotización ligada a esta orden.
            if quote_item_id not in quote_item_ids:
                raise HTTPException(422, "Quote item does not belong to the quote")
        result.append(
            PurchaseOrderItem(
                product_id=product_id,
                quote_item_id=quote_item_id,
                position=position,
                description=x.description,
                supplier_sku=x.supplier_sku,
                quantity=x.quantity,
                unit_cost=x.unit_cost,
                tax_rate=x.tax_rate,
                amount=line_amount(x.quantity, x.unit_cost),
                received_quantity=Decimal("0"),
            )
        )
    return result


def _next_sequence(db: Session, tenant_id) -> int:
    current = db.query(func.max(PurchaseOrder.sequence)).filter(PurchaseOrder.tenant_id == tenant_id).scalar()
    return (current or 0) + 1


# --- CRUD ---------------------------------------------------------------------

@router.get("", response_model=list[PurchaseOrderResponse])
def list_purchase_orders(
    supplier_id: uuid.UUID | None = None,
    quote_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("purchase_orders.view")),
):
    query = db.query(PurchaseOrder).filter(PurchaseOrder.tenant_id == user.tenant_id)
    if supplier_id:
        query = query.filter(PurchaseOrder.supplier_id == supplier_id)
    if quote_id:
        query = query.filter(PurchaseOrder.quote_id == quote_id)
    return [_serialize(x) for x in query.order_by(PurchaseOrder.created_at.desc()).all()]


@router.post("", response_model=PurchaseOrderResponse, status_code=status.HTTP_201_CREATED)
def create_purchase_order(
    payload: SavePurchaseOrderRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("purchase_orders.create")),
):
    supplier = _supplier(db, user.tenant_id, payload.supplier_id)
    quote = _quote(db, user.tenant_id, payload.quote_id)
    subtotal, tax, total = calculate_totals(payload.items)
    order = PurchaseOrder(
        tenant_id=user.tenant_id,
        sequence=_next_sequence(db, user.tenant_id),
        prefix="OC",
        supplier_id=supplier.id,
        quote_id=quote.id if quote else None,
        owner_user_id=user.id,
        issue_date=payload.issue_date,
        expected_date=payload.expected_date,
        currency=payload.currency or supplier.currency,
        payment_terms=supplier.payment_terms,
        credit_days=supplier.credit_days,
        subtotal=subtotal,
        tax=tax,
        total=total,
        status="draft",
        notes=payload.notes,
    )
    order.items = _build_items(db, user.tenant_id, payload.items, quote)
    db.add(order)
    db.commit()
    db.refresh(order)
    return _serialize(order)


@router.get("/{order_id}", response_model=PurchaseOrderResponse)
def get_purchase_order(
    order_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("purchase_orders.view")),
):
    return _serialize(_get(order_id, user.tenant_id, db))


@router.patch("/{order_id}", response_model=PurchaseOrderResponse)
def update_purchase_order(
    order_id: uuid.UUID,
    payload: SavePurchaseOrderRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("purchase_orders.update")),
):
    order = _get(order_id, user.tenant_id, db)
    if order.status != "draft":
        raise HTTPException(409, "Only draft purchase orders can be edited")
    supplier = _supplier(db, user.tenant_id, payload.supplier_id, current_id=order.supplier_id)
    quote = _quote(db, user.tenant_id, payload.quote_id)
    subtotal, tax, total = calculate_totals(payload.items)
    if supplier.id != order.supplier_id:
        # Cambió de proveedor: se toman sus condiciones de pago vigentes.
        order.payment_terms, order.credit_days = supplier.payment_terms, supplier.credit_days
    order.supplier_id = supplier.id
    order.quote_id = quote.id if quote else None
    order.issue_date = payload.issue_date
    order.expected_date = payload.expected_date
    if payload.currency:
        order.currency = payload.currency
    order.subtotal, order.tax, order.total = subtotal, tax, total
    order.notes = payload.notes
    order.items = _build_items(db, user.tenant_id, payload.items, quote)
    db.commit()
    db.refresh(order)
    return _serialize(order)


@router.patch("/{order_id}/status", response_model=PurchaseOrderResponse)
def update_purchase_order_status(
    order_id: uuid.UUID,
    payload: UpdatePurchaseOrderStatusRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("purchase_orders.status")),
):
    order = _get(order_id, user.tenant_id, db)
    allowed = {"draft": {"sent", "cancelled"}, "sent": {"cancelled"}}
    if payload.status not in allowed.get(order.status, set()):
        raise HTTPException(409, "Invalid purchase order status transition")
    # Con pagos aplicados no se cancela: primero hay que anularlos.
    if payload.status == "cancelled" and payables.paid_amount(order) > 0:
        raise HTTPException(409, "Purchase order has payments")
    order.status = payload.status
    db.commit()
    db.refresh(order)
    return _serialize(order)


@router.post("/{order_id}/receive", response_model=PurchaseOrderResponse)
def receive_purchase_order(
    order_id: uuid.UUID,
    payload: ReceivePurchaseOrderRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("purchase_orders.receive")),
):
    """Registra mercancía recibida (total o parcial) de una orden enviada."""
    order = _get(order_id, user.tenant_id, db)
    if order.status not in ("sent", "partial"):
        raise HTTPException(409, "Only sent purchase orders can be received")
    items = {str(x.id): x for x in order.items}
    received = []
    for line in payload.items:
        item = items.get(line.item_id)
        if not item:
            raise HTTPException(422, "Item does not belong to the purchase order")
        ensure_quantity_allowed(item.product, line.quantity)
        pending = item.quantity - item.received_quantity
        if line.quantity > pending:
            raise HTTPException(
                422,
                {"code": "RECEIVED_EXCEEDS_PENDING", "item": item.description, "pending": str(pending)},
            )
        item.received_quantity = item.received_quantity + line.quantity
        received.append({"item": item.description, "quantity": str(line.quantity)})
    complete = all(x.received_quantity >= x.quantity for x in order.items)
    order.status = "received" if complete else "partial"
    folio = _serialize(order).folio
    # Lo recibido entra al inventario al costo de la orden (solo productos).
    today = payables.local_today()
    for line in payload.items:
        item = items[line.item_id]
        if line.quantity > 0 and inventory.tracks_stock(item.product):
            inventory.apply_movement(
                db,
                item.product,
                line.quantity,
                movement_type="in",
                source="purchase_receipt",
                tenant_id=user.tenant_id,
                user_id=user.id,
                movement_date=today,
                unit_cost=item.unit_cost,
                currency=order.currency,
                purchase_order_id=order.id,
                reference=folio,
            )
    record_event(
        db,
        "purchase_order.received",
        f"Registró la recepción {'total' if complete else 'parcial'} de la orden de compra {folio}",
        tenant_id=user.tenant_id,
        entity="purchase_orders",
        entity_id=order.id,
        details={"folio": folio, "items": received},
    )
    db.commit()
    db.refresh(order)
    return _serialize(order)


# --- Generar desde una cotización aceptada -----------------------------------

def _best_offer(db: Session, tenant_id, product_id, currency: str) -> SupplierProduct | None:
    """Costo más conveniente de un producto entre proveedores activos.

    Se prefiere la misma moneda que la cotización (para comparar utilidad sin
    tipo de cambio); si nadie la ofrece en esa moneda, se toma la más barata.
    """
    offers = (
        db.query(SupplierProduct)
        .join(Supplier, Supplier.id == SupplierProduct.supplier_id)
        .filter(
            SupplierProduct.tenant_id == tenant_id,
            SupplierProduct.product_id == product_id,
            Supplier.status == "active",
        )
        .all()
    )
    if not offers:
        return None
    return min(offers, key=lambda x: (x.currency != currency, x.cost, x.supplier.company_name))


@router.post("/from-quote/{quote_id}", response_model=GenerateFromQuoteResponse, status_code=201)
def generate_from_quote(
    quote_id: uuid.UUID,
    tz: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("purchase_orders.create")),
):
    """Crea órdenes en borrador para una cotización aceptada: una por proveedor,
    eligiendo el costo más conveniente de cada producto. Las partidas sin
    producto del catálogo o sin proveedor ligado se informan para capturarlas
    a mano."""
    quote = _quote(db, user.tenant_id, str(quote_id))
    already = (
        db.query(PurchaseOrder.id)
        .filter(
            PurchaseOrder.tenant_id == user.tenant_id,
            PurchaseOrder.quote_id == quote.id,
            PurchaseOrder.status != "cancelled",
        )
        .first()
    )
    if already:
        raise HTTPException(409, "Purchase orders already generated for this quote")

    groups: dict[tuple, list[tuple[QuoteItem, SupplierProduct]]] = {}
    unassigned: list[str] = []
    for item in quote.items:
        offer = _best_offer(db, user.tenant_id, item.product_id, quote.currency) if item.product_id else None
        if not offer:
            unassigned.append(item.description)
            continue
        groups.setdefault((offer.supplier_id, offer.currency), []).append((item, offer))

    if not groups:
        raise HTTPException(422, {"code": "NOTHING_TO_ORDER", "unassigned": unassigned})

    # "Hoy" en la zona horaria del usuario: el servidor trabaja en UTC.
    today = datetime.now(resolve_timezone(tz or DEFAULT_TIMEZONE)).date()
    sequence = _next_sequence(db, user.tenant_id)
    created = []
    for (supplier_id, currency), lines in groups.items():
        supplier = lines[0][1].supplier
        lead_times = [
            o.lead_time_days if o.lead_time_days is not None else supplier.lead_time_days for _q, o in lines
        ]
        lead_times = [x for x in lead_times if x is not None]
        requests = [
            PurchaseOrderItemRequest(
                product_id=str(q.product_id),
                quote_item_id=str(q.id),
                description=q.description,
                supplier_sku=o.supplier_sku,
                quantity=q.quantity,
                unit_cost=o.cost,
                tax_rate=q.product.tax_rate if q.product else Decimal("16"),
            )
            for q, o in lines
        ]
        subtotal, tax, total = calculate_totals(requests)
        order = PurchaseOrder(
            tenant_id=user.tenant_id,
            sequence=sequence,
            prefix="OC",
            supplier_id=supplier_id,
            quote_id=quote.id,
            owner_user_id=user.id,
            issue_date=today,
            expected_date=today + timedelta(days=max(lead_times)) if lead_times else None,
            currency=currency,
            payment_terms=supplier.payment_terms,
            credit_days=supplier.credit_days,
            subtotal=subtotal,
            tax=tax,
            total=total,
            status="draft",
        )
        order.items = _build_items(db, user.tenant_id, requests, quote)
        db.add(order)
        created.append(order)
        sequence += 1
    db.commit()
    for order in created:
        db.refresh(order)
    return GenerateFromQuoteResponse(orders=[_serialize(x) for x in created], unassigned=unassigned)


# --- PDF ----------------------------------------------------------------------

def _payment_label(order: PurchaseOrderResponse) -> str:
    if order.payment_terms == "credit":
        return f"Crédito a {order.credit_days} días"
    return PAYMENT_LABELS.get(order.payment_terms, order.payment_terms)


def _render_pdf(data: PurchaseOrderResponse, tenant: Tenant | None, *, show_status: bool = True) -> io.BytesIO:
    """PDF para enviar al proveedor, con la identidad de la empresa que compra
    (mismo diseño que las cotizaciones). El recuadro de estado es información
    interna: no va en el PDF que se envía al proveedor (show_status=False)."""
    buffer = io.BytesIO()
    navy, blue, gold = colors.HexColor("#123040"), colors.HexColor("#275d78"), colors.HexColor("#d78d36")
    ink, muted, line = colors.HexColor("#132735"), colors.HexColor("#5f6b76"), colors.HexColor("#dfe4e8")
    soft, white = colors.HexColor("#f3f6f8"), colors.white
    styles = getSampleStyleSheet()
    body = ParagraphStyle("POBody", parent=styles["BodyText"], fontName="Helvetica", fontSize=9.5, leading=14, textColor=ink)
    small = ParagraphStyle("POSmall", parent=body, fontSize=8, leading=11, textColor=muted)
    label = ParagraphStyle("POLabel", parent=small, fontName="Helvetica-Bold", fontSize=7.5, leading=10, textColor=blue, spaceAfter=3)
    header = ParagraphStyle("POHeader", parent=label, textColor=white)
    title = ParagraphStyle("POTitle", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=navy, spaceAfter=4)
    right = ParagraphStyle("PORight", parent=body, alignment=TA_RIGHT)
    total_style = ParagraphStyle("POTotal", parent=right, fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=white)
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=1.5 * cm, leftMargin=1.5 * cm, topMargin=3.0 * cm, bottomMargin=1.7 * cm)
    company = (tenant.name if tenant else None) or "Empresa"

    def decorate_page(canvas, document):
        width, height = letter
        canvas.saveState()
        canvas.setFillColor(navy)
        canvas.rect(0, height - 2.15 * cm, width, 2.15 * cm, fill=1, stroke=0)
        name_x = 1.5 * cm
        logo_path = Path(settings.MEDIA_ROOT) / "logos" / f"{tenant.id}.webp" if tenant else None
        if logo_path and logo_path.exists():
            logo = ImageReader(str(logo_path))
            source_width, source_height = logo.getSize()
            max_width, max_height = 3.8 * cm, 1.35 * cm
            scale = min(max_width / source_width, max_height / source_height)
            logo_width, logo_height = source_width * scale, source_height * scale
            canvas.setFillColor(white)
            canvas.roundRect(1.5 * cm, height - 1.75 * cm, max_width, 1.35 * cm, 0.12 * cm, fill=1, stroke=0)
            canvas.drawImage(logo, 1.5 * cm + (max_width - logo_width) / 2, height - 1.75 * cm + (1.35 * cm - logo_height) / 2, width=logo_width, height=logo_height, mask="auto")
            name_x = 1.5 * cm + max_width + 0.45 * cm
        legal = " · ".join(x for x in [(tenant.legal_name if tenant else None), (f"RFC {tenant.tax_id}" if tenant and tenant.tax_id else None)] if x)
        canvas.setFillColor(white)
        canvas.setFont("Helvetica-Bold", 15 if legal else 16)
        canvas.drawString(name_x, height - (1.05 if legal else 1.25) * cm, company[:48])
        canvas.setFillColor(colors.HexColor("#a9c9d8"))
        canvas.setFont("Helvetica", 7.5)
        if legal:
            canvas.drawString(name_x, height - 1.5 * cm, legal[:80])
        contact = [x for x in [(tenant.contact_email if tenant else None), (tenant.contact_phone if tenant else None), (tenant.website if tenant else None)] if x]
        for index, value in enumerate(contact[:3]):
            canvas.drawRightString(width - 1.5 * cm, height - (0.8 + index * 0.38) * cm, value[:60])
        canvas.setStrokeColor(line)
        canvas.line(1.5 * cm, 1.25 * cm, width - 1.5 * cm, 1.25 * cm)
        canvas.setFillColor(muted)
        canvas.drawRightString(width - 1.5 * cm, 0.75 * cm, f"Página {document.page}")
        canvas.restoreState()

    heading = Table(
        [
            [Paragraph(f"Orden de compra <font color='#275d78'>{data.folio}</font>", title), Paragraph(f"<b>{STATUS_LABELS.get(data.status, data.status.upper())}</b>", right)],
            [Paragraph(company, body), ""],
        ],
        colWidths=[12.5 * cm, 5.0 * cm],
    )
    heading.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (1, 0), (1, 0), soft), ("BOX", (1, 0), (1, 0), 0.5, line), ("LEFTPADDING", (1, 0), (1, 0), 10), ("RIGHTPADDING", (1, 0), (1, 0), 10), ("TOPPADDING", (1, 0), (1, 0), 7), ("BOTTOMPADDING", (1, 0), (1, 0), 7)]))
    if not show_status:
        heading = Table([[Paragraph(f"Orden de compra <font color='#275d78'>{data.folio}</font>", title)], [Paragraph(company, body)]], colWidths=[17.5 * cm])
        heading.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    expected = data.expected_date.strftime("%d/%m/%Y") if data.expected_date else "Por confirmar"
    supplier_card = Table(
        [
            [Paragraph("PROVEEDOR", label), Paragraph("CONDICIONES", label)],
            [
                Paragraph(f"<b>{data.supplier_name}</b><br/>{data.supplier_contact or 'Sin contacto registrado'}<br/><font color='#5f6b76'>{data.supplier_email or 'Sin correo registrado'}</font>", body),
                Paragraph(f"Emisión: <b>{data.issue_date.strftime('%d/%m/%Y')}</b><br/>Entrega esperada: <b>{expected}</b><br/>Pago: <b>{_payment_label(data)}</b><br/>Solicita: <b>{data.owner_name}</b>", body),
            ],
        ],
        colWidths=[9.0 * cm, 8.5 * cm],
    )
    supplier_card.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), soft), ("BOX", (0, 0), (-1, -1), 0.6, line), ("LINEBEFORE", (1, 0), (1, -1), 0.6, line), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12), ("TOPPADDING", (0, 0), (-1, 0), 10), ("BOTTOMPADDING", (0, 1), (-1, 1), 11)]))

    rows = [[Paragraph(x, header) for x in ("DESCRIPCIÓN", "CLAVE", "CANT.", f"COSTO ({data.currency})", "IVA", f"IMPORTE ({data.currency})")]]
    rows += [
        [Paragraph(x.description, body), Paragraph(x.supplier_sku or "—", small), f"{x.quantity:,.2f}", f"${x.unit_cost:,.2f}", f"{x.tax_rate:,.0f}%", f"${x.amount:,.2f}"]
        for x in data.items
    ]
    items_table = Table(rows, colWidths=[6.0 * cm, 2.3 * cm, 1.6 * cm, 2.8 * cm, 1.4 * cm, 3.4 * cm], repeatRows=1)
    item_style = [("BACKGROUND", (0, 0), (-1, 0), navy), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (2, 1), (-1, -1), "RIGHT"), ("GRID", (0, 0), (-1, -1), 0.35, line), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]
    for row_index in range(2, len(rows), 2):
        item_style.append(("BACKGROUND", (0, row_index), (-1, row_index), colors.HexColor("#f8fafb")))
    items_table.setStyle(TableStyle(item_style))

    totals = Table(
        [
            [Paragraph("Subtotal", body), Paragraph(f"${data.subtotal:,.2f} {data.currency}", right)],
            [Paragraph("IVA", body), Paragraph(f"${data.tax:,.2f} {data.currency}", right)],
            [Paragraph("TOTAL", total_style), Paragraph(f"${data.total:,.2f} {data.currency}", total_style)],
        ],
        colWidths=[3.8 * cm, 4.7 * cm],
    )
    totals.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 1), soft), ("BACKGROUND", (0, 2), (-1, 2), blue), ("BOX", (0, 0), (-1, -1), 0.6, line), ("LINEABOVE", (0, 2), (-1, 2), 1, gold), ("LEFTPADDING", (0, 0), (-1, -1), 11), ("RIGHTPADDING", (0, 0), (-1, -1), 11), ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    totals_wrapper = Table([["", totals]], colWidths=[9.0 * cm, 8.5 * cm])
    totals_wrapper.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))

    story = [heading, Spacer(1, 14), supplier_card, Spacer(1, 18), items_table, Spacer(1, 14), totals_wrapper]
    if data.notes:
        notes = Table([[Paragraph("NOTAS", label)], [Paragraph(data.notes, body)]], colWidths=[17.5 * cm])
        notes.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fff8ef")), ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#efd1a8")), ("LEFTPADDING", (0, 0), (-1, -1), 11), ("RIGHTPADDING", (0, 0), (-1, -1), 11), ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        story.extend([Spacer(1, 16), notes])
    doc.build(story, onFirstPage=decorate_page, onLaterPages=decorate_page)
    buffer.seek(0)
    return buffer


@router.get("/{order_id}/pdf")
def purchase_order_pdf(
    order_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("purchase_orders.view")),
):
    data = _serialize(_get(order_id, user.tenant_id, db))
    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
    return StreamingResponse(
        _render_pdf(data, tenant),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{data.folio}.pdf"'},
    )


@router.post("/{order_id}/send", response_model=PurchaseOrderResponse)
def send_purchase_order_email(
    order_id: uuid.UUID,
    payload: SendPurchaseOrderEmailRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("purchase_orders.status")),
    email_service: EmailService = Depends(get_email_service),
):
    """Envía la orden (PDF adjunto) al correo del proveedor.

    - Remitente: quien solicita la orden; las respuestas del proveedor le llegan a él.
    - Un borrador pasa a "enviada" solo si el correo se envió bien; una orden ya
      enviada se puede reenviar.
    """
    order = _get(order_id, user.tenant_id, db)
    if order.status not in ("draft", "sent"):
        raise HTTPException(409, "Only draft or sent purchase orders can be emailed")
    if not order.supplier.email:
        raise HTTPException(422, "Supplier has no email")
    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
    data = _serialize(order)
    company = (tenant.name if tenant else None) or "Empresa"
    owner = order.owner
    sender = EmailAddress(email=owner.email, name=owner.full_name or None)
    recipient = EmailAddress(email=order.supplier.email, name=order.supplier.contact_name or order.supplier.company_name)
    greeting = f"Hola {order.supplier.contact_name}," if order.supplier.contact_name else "Hola,"
    expected = f" Fecha de entrega esperada: {order.expected_date.strftime('%d/%m/%Y')}." if order.expected_date else ""
    summary = (
        f"Te compartimos la orden de compra {data.folio} de {company} por un total de "
        f"${data.total:,.2f} {data.currency}.{expected}"
    )
    message = (payload.message or "").strip()
    signature = [owner.full_name or owner.email, company, owner.email]
    closing = "Saludos,\n" + "\n".join(signature)
    text = "\n\n".join(x for x in [greeting, summary, message, "Encontrarás el detalle en el PDF adjunto.", closing] if x)
    html = (
        f"<p>{escape(greeting)}</p><p>{escape(summary)}</p>"
        + (f"<p>{escape(message).replace(chr(10), '<br/>')}</p>" if message else "")
        + "<p>Encontrarás el detalle en el PDF adjunto.</p>"
        + "<p>Saludos,<br/>" + "<br/>".join(escape(x) for x in signature) + "</p>"
    )
    pdf = _render_pdf(data, tenant, show_status=False).getvalue()
    try:
        email_service.send_document(
            sender=sender,
            recipient=recipient,
            subject=f"Orden de compra {data.folio} - {company}",
            text=text,
            html=html,
            attachment=EmailAttachment(filename=f"{data.folio}.pdf", content=pdf),
        )
    except Exception as exc:
        logger.exception("Purchase order email delivery failed order=%s", order.id)
        raise HTTPException(502, "Email delivery failed") from exc

    was_draft = order.status == "draft"
    if was_draft:
        order.status = "sent"
    record_event(
        db,
        "purchase_order.email_sent",
        f"Envió por correo la orden de compra {data.folio} a {order.supplier.email}",
        tenant_id=user.tenant_id,
        entity="purchase_orders",
        entity_id=order.id,
        details={"folio": data.folio, "from": sender.formatted(), "to": recipient.formatted(), "marked_sent": was_draft},
    )
    db.commit()
    db.refresh(order)
    return _serialize(order)
