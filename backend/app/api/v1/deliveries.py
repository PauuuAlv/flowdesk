"""Entregas a clientes de cotizaciones aceptadas, con evidencias y remisión."""
import io
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from reportlab.lib import colors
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
from app.models.delivery import Delivery, DeliveryEvidence, DeliveryItem
from app.models.quote import Quote
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.delivery import (
    CreateDeliveryRequest,
    DeliverRequest,
    DeliveryItemResponse,
    DeliveryResponse,
    DeliveryStatusRequest,
    DeliverySummary,
    EvidenceKind,
    EvidenceResponse,
    PendingQuote,
    PendingQuoteItem,
    UpdateDeliveryRequest,
)
from app.security.permissions import require_permission
from app.services import file_storage, inventory, payables
from app.services.audit_report import resolve_timezone
from app.services.quantities import allows_fractions, ensure_quantity_allowed

router = APIRouter()

EVIDENCE_FOLDER = "delivery_evidences"
OPEN_STATUSES = ("scheduled", "in_transit")
STATUS_LABELS = {
    "scheduled": "Programada",
    "in_transit": "En camino",
    "delivered": "Entregada",
    "cancelled": "Cancelada",
}
KIND_LABELS = {"photo": "foto", "signature": "firma", "document": "documento", "other": "archivo"}


def _uuid(value, detail: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise HTTPException(404, detail) from exc


def _folio(delivery: Delivery) -> str:
    year = delivery.created_at.year if delivery.created_at else datetime.now().year
    return f"{delivery.prefix or 'ENT'}-{year}-{delivery.sequence:04d}"


def _quote_folio(quote: Quote) -> str:
    return f"{quote.prefix or 'COT'}-{quote.issue_date.year}-{quote.sequence:04d}"


def _get(db: Session, tenant_id, delivery_id) -> Delivery:
    delivery = (
        db.query(Delivery)
        .filter(Delivery.id == _uuid(delivery_id, "Delivery not found"), Delivery.tenant_id == tenant_id)
        .first()
    )
    if not delivery:
        raise HTTPException(404, "Delivery not found")
    return delivery


def _accepted_quote(db: Session, tenant_id, quote_id) -> Quote:
    quote = (
        db.query(Quote)
        .filter(Quote.id == _uuid(quote_id, "Quote not found"), Quote.tenant_id == tenant_id)
        .first()
    )
    if not quote:
        raise HTTPException(404, "Quote not found")
    if quote.status != "accepted":
        raise HTTPException(409, {"code": "QUOTE_NOT_ACCEPTED", "message": "Solo se entregan cotizaciones aceptadas."})
    return quote


def _owner(db: Session, tenant_id, owner_user_id: str | None, fallback) -> uuid.UUID:
    if not owner_user_id:
        return fallback
    owner = (
        db.query(User)
        .filter(User.id == _uuid(owner_user_id, "Owner not found"), User.tenant_id == tenant_id, User.status == "active")
        .first()
    )
    if not owner:
        raise HTTPException(404, "Owner not found")
    return owner.id


def _serialize_evidence(evidence: DeliveryEvidence) -> EvidenceResponse:
    return EvidenceResponse(
        id=str(evidence.id),
        kind=evidence.kind,
        filename=evidence.filename,
        content_type=evidence.content_type,
        size=evidence.size,
        notes=evidence.notes,
        created_at=evidence.created_at,
    )


def _serialize(delivery: Delivery) -> DeliveryResponse:
    return DeliveryResponse(
        id=str(delivery.id),
        folio=_folio(delivery),
        quote_id=str(delivery.quote_id),
        quote_folio=_quote_folio(delivery.quote),
        client_id=str(delivery.client_id),
        client_name=delivery.client.company_name,
        owner_user_id=str(delivery.owner_user_id),
        owner_name=delivery.owner.full_name or delivery.owner.email,
        scheduled_date=delivery.scheduled_date,
        address=delivery.address,
        contact_name=delivery.contact_name,
        contact_phone=delivery.contact_phone,
        status=delivery.status,
        delivered_at=delivery.delivered_at,
        received_by=delivery.received_by,
        notes=delivery.notes,
        cancel_reason=delivery.cancel_reason,
        items=[
            DeliveryItemResponse(
                id=str(item.id),
                quote_item_id=str(item.quote_item_id),
                product_id=str(item.product_id) if item.product_id else None,
                description=item.description,
                quantity=item.quantity,
                tracks_stock=inventory.tracks_stock(item.product),
                stock_available=item.product.stock_quantity if inventory.tracks_stock(item.product) else None,
                allows_fractions=allows_fractions(item.product),
            )
            for item in delivery.items
        ],
        evidences=[_serialize_evidence(e) for e in delivery.evidences],
        created_at=delivery.created_at,
    )


def _summary(delivery: Delivery) -> DeliverySummary:
    return DeliverySummary(
        id=str(delivery.id),
        folio=_folio(delivery),
        quote_id=str(delivery.quote_id),
        quote_folio=_quote_folio(delivery.quote),
        client_id=str(delivery.client_id),
        client_name=delivery.client.company_name,
        owner_name=delivery.owner.full_name or delivery.owner.email,
        scheduled_date=delivery.scheduled_date,
        status=delivery.status,
        delivered_at=delivery.delivered_at,
        received_by=delivery.received_by,
        items_count=len(delivery.items),
        evidences_count=len(delivery.evidences),
    )


def _quantities_by_item(db: Session, quote_id, *, exclude_delivery_id=None) -> tuple[dict, dict]:
    """Cantidades ya entregadas y ya programadas (abiertas) por partida."""
    query = (
        db.query(DeliveryItem.quote_item_id, Delivery.status, func.sum(DeliveryItem.quantity))
        .join(Delivery, Delivery.id == DeliveryItem.delivery_id)
        .filter(Delivery.quote_id == quote_id, Delivery.status != "cancelled")
    )
    if exclude_delivery_id:
        query = query.filter(Delivery.id != exclude_delivery_id)
    delivered: dict = defaultdict(Decimal)
    scheduled: dict = defaultdict(Decimal)
    for item_id, state, total in query.group_by(DeliveryItem.quote_item_id, Delivery.status).all():
        (delivered if state == "delivered" else scheduled)[item_id] += total
    return delivered, scheduled


def _pending_quote(db: Session, quote: Quote) -> PendingQuote:
    delivered, scheduled = _quantities_by_item(db, quote.id)
    items = []
    for item in quote.items:
        done, planned = delivered[item.id], scheduled[item.id]
        stock = inventory.tracks_stock(item.product)
        items.append(
            PendingQuoteItem(
                quote_item_id=str(item.id),
                product_id=str(item.product_id) if item.product_id else None,
                description=item.description,
                quantity=item.quantity,
                delivered=done,
                scheduled=planned,
                pending=max(item.quantity - done - planned, Decimal("0")),
                tracks_stock=stock,
                stock_available=item.product.stock_quantity if stock else None,
                allows_fractions=allows_fractions(item.product),
            )
        )
    return PendingQuote(
        quote_id=str(quote.id),
        quote_folio=_quote_folio(quote),
        client_id=str(quote.client_id),
        client_name=quote.client.company_name,
        client_contact=quote.client.contact_name,
        client_phone=quote.client.phone,
        owner_user_id=str(quote.owner_user_id),
        owner_name=quote.owner.full_name or quote.owner.email,
        issue_date=quote.issue_date,
        items=items,
        fully_scheduled=all(i.pending <= 0 for i in items),
        fully_delivered=all(i.delivered >= i.quantity for i in items),
    )


def _next_sequence(db: Session, tenant_id) -> int:
    # La restricción única (tenant, sequence) evita folios repetidos si dos
    # entregas se crean al mismo tiempo.
    current = db.query(func.max(Delivery.sequence)).filter(Delivery.tenant_id == tenant_id).scalar()
    return (current or 0) + 1


def _apply_header(delivery: Delivery, payload, owner_id) -> None:
    delivery.scheduled_date = payload.scheduled_date
    delivery.owner_user_id = owner_id
    delivery.address = payload.address
    delivery.contact_name = payload.contact_name
    delivery.contact_phone = payload.contact_phone
    delivery.notes = payload.notes


def _event(db: Session, delivery: Delivery, action: str, description: str, user: User, **details) -> None:
    folio = _folio(delivery)
    record_event(
        db,
        f"delivery.{action}",
        description.format(folio=folio),
        tenant_id=user.tenant_id,
        entity="deliveries",
        entity_id=delivery.id,
        details={"folio": folio, **details},
    )


# --- Consultas -----------------------------------------------------------------

@router.get("", response_model=list[DeliverySummary])
def list_deliveries(
    status_filter: str | None = Query(default=None, alias="status", pattern="^(scheduled|in_transit|delivered|cancelled)$"),
    quote_id: uuid.UUID | None = None,
    client_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.view")),
):
    query = db.query(Delivery).filter(Delivery.tenant_id == user.tenant_id)
    if status_filter:
        query = query.filter(Delivery.status == status_filter)
    if quote_id:
        query = query.filter(Delivery.quote_id == quote_id)
    if client_id:
        query = query.filter(Delivery.client_id == client_id)
    deliveries = query.order_by(Delivery.scheduled_date.desc(), Delivery.sequence.desc()).limit(500).all()
    return [_summary(d) for d in deliveries]


@router.get("/pending-quotes", response_model=list[PendingQuote])
def pending_quotes(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.view")),
):
    """Cotizaciones aceptadas con partidas que aún no se programan ni entregan."""
    quotes = (
        db.query(Quote)
        .filter(Quote.tenant_id == user.tenant_id, Quote.status == "accepted")
        .order_by(Quote.issue_date.desc(), Quote.sequence.desc())
        .all()
    )
    result = [_pending_quote(db, q) for q in quotes]
    return [q for q in result if not q.fully_scheduled]


@router.get("/assignees")
def delivery_assignees(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.view")),
) -> list[dict]:
    """Usuarios activos que pueden quedar como responsables de una entrega."""
    users = (
        db.query(User)
        .filter(User.tenant_id == user.tenant_id, User.status == "active")
        .order_by(User.full_name, User.email)
        .all()
    )
    return [{"id": str(u.id), "name": u.full_name or u.email} for u in users]


@router.get("/quote/{quote_id}", response_model=PendingQuote)
def quote_delivery_status(
    quote_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.view")),
):
    """Avance de entrega de una cotización: entregado, programado y pendiente por partida."""
    quote = db.query(Quote).filter(Quote.id == quote_id, Quote.tenant_id == user.tenant_id).first()
    if not quote:
        raise HTTPException(404, "Quote not found")
    return _pending_quote(db, quote)


@router.get("/{delivery_id}", response_model=DeliveryResponse)
def get_delivery(
    delivery_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.view")),
):
    return _serialize(_get(db, user.tenant_id, delivery_id))


# --- Alta y cambios ------------------------------------------------------------

def _validate_items(db: Session, quote: Quote, lines, *, exclude_delivery_id=None) -> list[DeliveryItem]:
    by_id = {str(item.id): item for item in quote.items}
    delivered, scheduled = _quantities_by_item(db, quote.id, exclude_delivery_id=exclude_delivery_id)
    requested: dict = defaultdict(Decimal)
    for line in lines:
        if line.quote_item_id not in by_id:
            raise HTTPException(422, "Item does not belong to the quote")
        requested[line.quote_item_id] += line.quantity
    result = []
    for position, (item_id, quantity) in enumerate(requested.items(), 1):
        item = by_id[item_id]
        ensure_quantity_allowed(item.product, quantity)
        pending = item.quantity - delivered[item.id] - scheduled[item.id]
        if quantity > pending:
            raise HTTPException(
                422,
                {"code": "EXCEEDS_PENDING", "item": item.description, "pending": str(max(pending, Decimal("0")))},
            )
        result.append(
            DeliveryItem(
                quote_item_id=item.id,
                product_id=item.product_id,
                position=position,
                description=item.description,
                quantity=quantity,
            )
        )
    return result


@router.post("", response_model=DeliveryResponse, status_code=status.HTTP_201_CREATED)
def create_delivery(
    payload: CreateDeliveryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.create")),
):
    """Programa la entrega (total o parcial) de una cotización aceptada."""
    quote = _accepted_quote(db, user.tenant_id, payload.quote_id)
    items = _validate_items(db, quote, payload.items)
    delivery = Delivery(
        tenant_id=user.tenant_id,
        sequence=_next_sequence(db, user.tenant_id),
        prefix="ENT",
        quote_id=quote.id,
        client_id=quote.client_id,
        status="scheduled",
    )
    _apply_header(delivery, payload, _owner(db, user.tenant_id, payload.owner_user_id, user.id))
    delivery.items = items
    db.add(delivery)
    db.flush()
    db.refresh(delivery)
    _event(
        db, delivery, "created",
        f"Programó la entrega {{folio}} de la cotización {_quote_folio(quote)} para el "
        f"{payload.scheduled_date.strftime('%d/%m/%Y')}",
        user, quote=_quote_folio(quote),
    )
    db.commit()
    db.refresh(delivery)
    return _serialize(delivery)


@router.patch("/{delivery_id}", response_model=DeliveryResponse)
def update_delivery(
    delivery_id: uuid.UUID,
    payload: UpdateDeliveryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.update")),
):
    """Cambia fecha, responsable, dirección o contacto mientras siga abierta."""
    delivery = _get(db, user.tenant_id, delivery_id)
    if delivery.status not in OPEN_STATUSES:
        raise HTTPException(409, "Only open deliveries can be edited")
    _apply_header(delivery, payload, _owner(db, user.tenant_id, payload.owner_user_id, delivery.owner_user_id))
    db.commit()
    db.refresh(delivery)
    return _serialize(delivery)


@router.post("/{delivery_id}/status", response_model=DeliveryResponse)
def change_status(
    delivery_id: uuid.UUID,
    payload: DeliveryStatusRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.update")),
):
    """Programada ↔ en camino, o cancelar (con motivo) mientras no se entregue."""
    delivery = _get(db, user.tenant_id, delivery_id)
    if delivery.status not in OPEN_STATUSES:
        raise HTTPException(409, "Delivery is already closed")
    if payload.status == "cancelled":
        if not payload.reason or len(payload.reason) < 3:
            raise HTTPException(422, {"code": "REASON_REQUIRED", "message": "Indica el motivo de la cancelación."})
        delivery.cancel_reason = payload.reason
    delivery.status = payload.status
    _event(db, delivery, payload.status, f"Cambió la entrega {{folio}} a «{STATUS_LABELS[payload.status]}»",
           user, reason=payload.reason)
    db.commit()
    db.refresh(delivery)
    return _serialize(delivery)


@router.post("/{delivery_id}/deliver", response_model=DeliveryResponse)
def deliver(
    delivery_id: uuid.UUID,
    payload: DeliverRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.update")),
):
    """Cierra la entrega con quién recibió. Los productos salen del inventario;
    si alguno no tiene existencias suficientes, no se registra nada (409)."""
    delivery = _get(db, user.tenant_id, delivery_id)
    if delivery.status not in OPEN_STATUSES:
        raise HTTPException(409, "Delivery is already closed")
    delivered_at = payload.delivered_at or datetime.now(timezone.utc)
    if delivered_at.tzinfo is None:
        delivered_at = delivered_at.replace(tzinfo=timezone.utc)
    folio = _folio(delivery)
    local_date = delivered_at.astimezone(resolve_timezone(payables.DEFAULT_TIMEZONE)).date()
    for item in delivery.items:
        if inventory.tracks_stock(item.product):
            inventory.apply_movement(
                db,
                item.product,
                -item.quantity,
                movement_type="out",
                source="delivery",
                tenant_id=user.tenant_id,
                user_id=user.id,
                movement_date=local_date,
                delivery_id=delivery.id,
                reference=folio,
                notes=f"Entrega a {delivery.client.company_name}",
            )
    delivery.status = "delivered"
    delivery.delivered_at = delivered_at
    delivery.received_by = payload.received_by
    if payload.notes:
        delivery.notes = f"{delivery.notes}\n\n{payload.notes}" if delivery.notes else payload.notes
    _event(db, delivery, "delivered", f"Registró la entrega {{folio}}, recibida por {payload.received_by}",
           user, received_by=payload.received_by)
    db.commit()
    db.refresh(delivery)
    return _serialize(delivery)


# --- Evidencias ----------------------------------------------------------------

def _evidence(delivery: Delivery, evidence_id) -> DeliveryEvidence:
    evidence = next((e for e in delivery.evidences if str(e.id) == str(evidence_id)), None)
    if not evidence:
        raise HTTPException(404, "Evidence not found")
    return evidence


@router.post("/{delivery_id}/evidences", response_model=EvidenceResponse, status_code=status.HTTP_201_CREATED)
async def upload_evidence(
    delivery_id: uuid.UUID,
    file: UploadFile = File(...),
    kind: EvidenceKind = Form(default="photo"),
    notes: str | None = Form(default=None, max_length=300),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.update")),
):
    """Foto, firma de recibido o documento (PDF, JPG, PNG o WebP de hasta 10 MB)."""
    delivery = _get(db, user.tenant_id, delivery_id)
    if delivery.status == "cancelled":
        raise HTTPException(409, "Delivery is cancelled")
    if len(delivery.evidences) >= 30:
        raise HTTPException(409, {"code": "TOO_MANY_EVIDENCES", "message": "Una entrega admite hasta 30 evidencias."})
    content, content_type, extension = await file_storage.read_validated(file)
    evidence = DeliveryEvidence(
        tenant_id=user.tenant_id,
        delivery_id=delivery.id,
        kind=kind,
        file_path=file_storage.save(EVIDENCE_FOLDER, user.tenant_id, delivery.id, content, extension),
        filename=file_storage.clean_filename(file.filename, extension, "evidencia"),
        content_type=content_type,
        size=len(content),
        notes=" ".join(notes.split())[:300] if notes and notes.strip() else None,
    )
    db.add(evidence)
    db.flush()
    _event(db, delivery, "evidence_added", f"Agregó una {KIND_LABELS[kind]} ({evidence.filename}) a la entrega {{folio}}",
           user, filename=evidence.filename)
    db.commit()
    db.refresh(evidence)
    return _serialize_evidence(evidence)


@router.get("/{delivery_id}/evidences/{evidence_id}")
def download_evidence(
    delivery_id: uuid.UUID,
    evidence_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.view")),
):
    evidence = _evidence(_get(db, user.tenant_id, delivery_id), evidence_id)
    return file_storage.file_response(EVIDENCE_FOLDER, evidence.file_path, evidence.filename, evidence.content_type)


@router.delete("/{delivery_id}/evidences/{evidence_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_evidence(
    delivery_id: uuid.UUID,
    evidence_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.update")),
):
    delivery = _get(db, user.tenant_id, delivery_id)
    evidence = _evidence(delivery, evidence_id)
    file_storage.delete(EVIDENCE_FOLDER, evidence.file_path)
    _event(db, delivery, "evidence_removed", f"Quitó la evidencia {evidence.filename} de la entrega {{folio}}",
           user, filename=evidence.filename)
    delivery.evidences.remove(evidence)
    db.delete(evidence)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Remisión en PDF -------------------------------------------------------------

def _render_pdf(data: DeliveryResponse, tenant: Tenant | None) -> io.BytesIO:
    """Remisión para imprimir y firmar al entregar."""
    buffer = io.BytesIO()
    navy, blue = colors.HexColor("#123040"), colors.HexColor("#275d78")
    ink, muted, line = colors.HexColor("#132735"), colors.HexColor("#5f6b76"), colors.HexColor("#dfe4e8")
    soft, white = colors.HexColor("#f3f6f8"), colors.white
    styles = getSampleStyleSheet()
    body = ParagraphStyle("DBody", parent=styles["BodyText"], fontName="Helvetica", fontSize=9.5, leading=14, textColor=ink)
    label = ParagraphStyle("DLabel", parent=body, fontName="Helvetica-Bold", fontSize=7.5, leading=10, textColor=blue, spaceAfter=3)
    header = ParagraphStyle("DHeader", parent=label, textColor=white)
    title = ParagraphStyle("DTitle", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=navy)
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=1.5 * cm, leftMargin=1.5 * cm, topMargin=3.0 * cm, bottomMargin=1.7 * cm)
    company = (tenant.name if tenant else None) or "Empresa"

    def decorate(canvas, document):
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
            canvas.setFillColor(white)
            canvas.roundRect(1.5 * cm, height - 1.75 * cm, max_width, max_height, 0.12 * cm, fill=1, stroke=0)
            canvas.drawImage(logo, 1.5 * cm + (max_width - source_width * scale) / 2,
                             height - 1.75 * cm + (max_height - source_height * scale) / 2,
                             width=source_width * scale, height=source_height * scale, mask="auto")
            name_x = 1.5 * cm + max_width + 0.45 * cm
        canvas.setFillColor(white)
        canvas.setFont("Helvetica-Bold", 16)
        canvas.drawString(name_x, height - 1.25 * cm, company[:48])
        canvas.setStrokeColor(line)
        canvas.line(1.5 * cm, 1.25 * cm, width - 1.5 * cm, 1.25 * cm)
        canvas.setFillColor(muted)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawRightString(width - 1.5 * cm, 0.75 * cm, f"Página {document.page}")
        canvas.restoreState()

    text = lambda value: escape(value or "—").replace("\n", "<br/>")  # noqa: E731
    info = Table(
        [
            [Paragraph("CLIENTE", label), Paragraph("ENTREGA", label)],
            [
                Paragraph(f"<b>{text(data.client_name)}</b><br/>Contacto: {text(data.contact_name)}<br/>"
                          f"Teléfono: {text(data.contact_phone)}<br/>Dirección: {text(data.address)}", body),
                Paragraph(f"Fecha programada: <b>{data.scheduled_date.strftime('%d/%m/%Y')}</b><br/>"
                          f"Cotización: <b>{data.quote_folio}</b><br/>Responsable: <b>{text(data.owner_name)}</b><br/>"
                          f"Estado: <b>{STATUS_LABELS[data.status]}</b>", body),
            ],
        ],
        colWidths=[9.5 * cm, 8.0 * cm],
    )
    info.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), soft), ("BOX", (0, 0), (-1, -1), 0.6, line),
                              ("LINEBEFORE", (1, 0), (1, -1), 0.6, line), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                              ("TOPPADDING", (0, 0), (-1, 0), 10), ("BOTTOMPADDING", (0, 1), (-1, 1), 11)]))
    rows = [[Paragraph(x, header) for x in ("#", "DESCRIPCIÓN", "CANTIDAD", "RECIBIDO")]]
    rows += [[str(i), Paragraph(text(x.description), body), f"{x.quantity.normalize():f}", ""] for i, x in enumerate(data.items, 1)]
    items = Table(rows, colWidths=[1.0 * cm, 11.0 * cm, 2.5 * cm, 3.0 * cm], repeatRows=1)
    items.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.35, line),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (2, 1), (2, -1), "RIGHT"),
                               ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    received = (
        f"Recibió: <b>{text(data.received_by)}</b> · "
        f"{data.delivered_at.astimezone(resolve_timezone(payables.DEFAULT_TIMEZONE)).strftime('%d/%m/%Y %H:%M')}"
        if data.delivered_at else "Nombre de quien recibe · fecha y hora"
    )
    signature = Table(
        [["", ""], [Paragraph(received, body), Paragraph("Firma de recibido", body)]],
        colWidths=[10.5 * cm, 7.0 * cm], rowHeights=[1.6 * cm, None],
    )
    signature.setStyle(TableStyle([("LINEBELOW", (0, 0), (0, 0), 0.8, ink), ("LINEBELOW", (1, 0), (1, 0), 0.8, ink),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 18)]))
    story = [Paragraph(f"Remisión <font color='#275d78'>{data.folio}</font>", title), Spacer(1, 12), info,
             Spacer(1, 16), items]
    if data.notes:
        story += [Spacer(1, 14), Paragraph("NOTAS", label), Paragraph(text(data.notes), body)]
    story += [Spacer(1, 40), signature]
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    buffer.seek(0)
    return buffer


@router.get("/{delivery_id}/pdf")
def delivery_pdf(
    delivery_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("deliveries.view")),
):
    data = _serialize(_get(db, user.tenant_id, delivery_id))
    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
    return StreamingResponse(
        _render_pdf(data, tenant),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{data.folio}.pdf"'},
    )
