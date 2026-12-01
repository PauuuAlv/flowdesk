"""Tickets de soporte con responsable, estados y comentarios (EPIC-016)."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.v1.contracts import folio as contract_folio
from app.api.v1.leads import active_user
from app.core.audit import record_event
from app.core.database import get_db
from app.models.client import Client
from app.models.contact import Contact
from app.models.crm_service import Contract, Ticket, TicketComment
from app.models.notification import Notification
from app.models.user import User
from app.schemas.crm_service import (
    TicketCommentRequest,
    TicketCommentResponse,
    TicketDetail,
    TicketPayload,
    TicketResponse,
)
from app.security.permissions import require_permission
from app.services import payables
from app.services.web_push import dispatch_for_users

router = APIRouter()

STATUS_LABELS = {"open": "Abierto", "in_progress": "En proceso", "resolved": "Resuelto", "closed": "Cerrado"}
PRIORITY_LABELS = {"low": "baja", "normal": "normal", "high": "alta", "urgent": "urgente"}
OPEN_STATUSES = ("open", "in_progress")


def ticket_folio(ticket: Ticket) -> str:
    year = ticket.created_at.year if ticket.created_at else datetime.now().year
    return f"{ticket.prefix or 'TCK'}-{year}-{ticket.sequence:04d}"


def _name(user: User | None) -> str | None:
    return (user.full_name or user.email) if user else None


def serialize(ticket: Ticket, today=None) -> TicketResponse:
    today = today or payables.local_today()
    return TicketResponse(
        id=str(ticket.id), folio=ticket_folio(ticket), client_id=str(ticket.client_id),
        client_name=ticket.client.company_name,
        contract_id=str(ticket.contract_id) if ticket.contract_id else None,
        contract_folio=contract_folio(ticket.contract) if ticket.contract else None,
        contact_id=str(ticket.contact_id) if ticket.contact_id else None,
        contact_name=ticket.contact.full_name if ticket.contact else None,
        title=ticket.title, description=ticket.description, category=ticket.category, priority=ticket.priority,
        status=ticket.status, assignee_user_id=str(ticket.assignee_user_id) if ticket.assignee_user_id else None,
        assignee_name=_name(ticket.assignee), reporter_name=_name(ticket.reporter) or "",
        due_date=ticket.due_date,
        is_overdue=bool(ticket.due_date and ticket.due_date < today and ticket.status in OPEN_STATUSES),
        resolved_at=ticket.resolved_at, closed_at=ticket.closed_at,
        comments_count=len([c for c in ticket.comments if c.status_change != "assignment"]),
        created_at=ticket.created_at, updated_at=ticket.updated_at,
    )


def _detail(ticket: Ticket) -> TicketDetail:
    return TicketDetail(
        **serialize(ticket).model_dump(),
        comments=[
            TicketCommentResponse(
                id=str(c.id), user_id=str(c.user_id), user_name=_name(c.user) or "", body=c.body,
                is_internal=c.is_internal, status_change=c.status_change, created_at=c.created_at,
            )
            for c in ticket.comments
        ],
    )


def _get(db: Session, tenant_id, ticket_id) -> Ticket:
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id, Ticket.tenant_id == tenant_id).first()
    if not ticket:
        raise HTTPException(404, "Ticket not found")
    return ticket


def _related(db: Session, tenant_id, payload: TicketPayload):
    def uid(value):
        try:
            return uuid.UUID(value) if value else None
        except ValueError as exc:
            raise HTTPException(404, "Related record not found") from exc

    client = db.query(Client).filter(Client.id == uid(payload.client_id), Client.tenant_id == tenant_id).first()
    if not client:
        raise HTTPException(404, "Client not found")
    contract = contact = None
    if payload.contract_id:
        contract = db.query(Contract).filter(Contract.id == uid(payload.contract_id), Contract.tenant_id == tenant_id).first()
        if not contract or contract.client_id != client.id:
            raise HTTPException(409, {"code": "CONTRACT_MISMATCH", "message": "El contrato no es de ese cliente."})
    if payload.contact_id:
        contact = db.query(Contact).filter(Contact.id == uid(payload.contact_id), Contact.tenant_id == tenant_id).first()
        if not contact or contact.client_id != client.id:
            raise HTTPException(409, {"code": "CONTACT_MISMATCH", "message": "El contacto no es de ese cliente."})
    return client, contract, contact


def _notify_assignee(db: Session, ticket: Ticket, actor: User) -> set:
    """RF-057: aviso inmediato al nuevo responsable (si no es quien asigna)."""
    if not ticket.assignee_user_id or ticket.assignee_user_id == actor.id:
        return set()
    db.add(Notification(
        tenant_id=ticket.tenant_id, user_id=ticket.assignee_user_id,
        event_key=f"ticket:{ticket.id}:assigned:{uuid.uuid4().hex}"[:180], notification_type="ticket_assigned",
        title="Ticket asignado",
        message=f"{_name(actor)} te asignó {ticket_folio(ticket)} · {ticket.client.company_name}: {ticket.title}"[:300],
        route=f"/panel/tickets/{ticket.id}", is_read=False,
    ))
    return {ticket.assignee_user_id}


@router.get("", response_model=list[TicketResponse])
def list_tickets(
    search: str | None = Query(default=None, max_length=120),
    ticket_status: str | None = Query(default=None, alias="status", pattern="^(open|in_progress|resolved|closed)$"),
    client_id: uuid.UUID | None = None,
    mine: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("tickets.view")),
):
    query = db.query(Ticket).filter(Ticket.tenant_id == user.tenant_id)
    if search:
        term = f"%{search.strip()}%"
        query = query.join(Client, Client.id == Ticket.client_id).filter(or_(Ticket.title.ilike(term), Client.company_name.ilike(term)))
    if ticket_status:
        query = query.filter(Ticket.status == ticket_status)
    if client_id:
        query = query.filter(Ticket.client_id == client_id)
    if mine:
        query = query.filter(Ticket.assignee_user_id == user.id)
    today = payables.local_today()
    return [serialize(t, today) for t in query.order_by(Ticket.created_at.desc()).limit(1000).all()]


@router.post("", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
def create_ticket(
    payload: TicketPayload, background_tasks: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(require_permission("tickets.create")),
):
    client, contract, contact = _related(db, user.tenant_id, payload)
    assignee = active_user(db, user.tenant_id, payload.assignee_user_id, None) if payload.assignee_user_id else None
    sequence = (db.query(func.max(Ticket.sequence)).filter(Ticket.tenant_id == user.tenant_id).scalar() or 0) + 1
    ticket = Ticket(
        tenant_id=user.tenant_id, sequence=sequence, prefix="TCK", client_id=client.id,
        contract_id=contract.id if contract else None, contact_id=contact.id if contact else None,
        title=payload.title, description=payload.description, category=payload.category, priority=payload.priority,
        status="open", assignee_user_id=assignee.id if assignee else None, reporter_user_id=user.id,
        due_date=payload.due_date,
    )
    db.add(ticket)
    db.flush()
    db.refresh(ticket)
    recipients = _notify_assignee(db, ticket, user)
    record_event(
        db, "ticket.created", f"Creó el ticket {ticket_folio(ticket)} «{ticket.title}» de {client.company_name}",
        tenant_id=user.tenant_id, entity="tickets", entity_id=ticket.id,
    )
    db.commit()
    db.refresh(ticket)
    if recipients:
        background_tasks.add_task(dispatch_for_users, ticket.tenant_id, list(recipients))
    return _detail(ticket)


@router.get("/{ticket_id}", response_model=TicketDetail)
def get_ticket(ticket_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_permission("tickets.view"))):
    return _detail(_get(db, user.tenant_id, ticket_id))


@router.patch("/{ticket_id}", response_model=TicketDetail)
def update_ticket(
    ticket_id: uuid.UUID, payload: TicketPayload, background_tasks: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(require_permission("tickets.update")),
):
    """Edita datos y responsable (RF-050). El estado cambia con un comentario."""
    ticket = _get(db, user.tenant_id, ticket_id)
    client, contract, contact = _related(db, user.tenant_id, payload)
    previous_assignee = ticket.assignee_user_id
    assignee = active_user(db, user.tenant_id, payload.assignee_user_id, None) if payload.assignee_user_id else None
    ticket.client_id, ticket.contract_id = client.id, contract.id if contract else None
    ticket.contact_id = contact.id if contact else None
    for key in ("title", "description", "category", "priority", "due_date"):
        setattr(ticket, key, getattr(payload, key))
    ticket.assignee_user_id = assignee.id if assignee else None
    recipients = set()
    if ticket.assignee_user_id != previous_assignee:
        db.flush()
        db.refresh(ticket)
        recipients = _notify_assignee(db, ticket, user)
        db.add(TicketComment(
            tenant_id=user.tenant_id, ticket_id=ticket.id, user_id=user.id, is_internal=True,
            body=f"Asignó el ticket a {_name(assignee) or 'nadie'}.", status_change="assignment",
        ))
    db.commit()
    db.refresh(ticket)
    if recipients:
        background_tasks.add_task(dispatch_for_users, ticket.tenant_id, list(recipients))
    return _detail(ticket)


@router.post("/{ticket_id}/comments", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
def add_comment(
    ticket_id: uuid.UUID, payload: TicketCommentRequest, background_tasks: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(require_permission("tickets.update")),
):
    """RF-051/052: comentario de seguimiento y, si se indica, cambio de estado."""
    ticket = _get(db, user.tenant_id, ticket_id)
    status_change = None
    if payload.status and payload.status != ticket.status:
        status_change = f"{ticket.status}->{payload.status}"
        now = datetime.now(timezone.utc)
        ticket.status = payload.status
        if payload.status == "resolved":
            ticket.resolved_at = now
        if payload.status == "closed":
            ticket.closed_at = now
            ticket.resolved_at = ticket.resolved_at or now
        if payload.status in OPEN_STATUSES:
            ticket.resolved_at = ticket.closed_at = None
        record_event(
            db, "ticket.status", f"Cambió el ticket {ticket_folio(ticket)} a {STATUS_LABELS[payload.status]}",
            tenant_id=user.tenant_id, entity="tickets", entity_id=ticket.id,
        )
    db.add(TicketComment(
        tenant_id=user.tenant_id, ticket_id=ticket.id, user_id=user.id, body=payload.body,
        is_internal=payload.is_internal, status_change=status_change,
    ))
    # Quien tiene el ticket se entera del seguimiento que hacen otros.
    recipients = set()
    if ticket.assignee_user_id and ticket.assignee_user_id != user.id:
        db.add(Notification(
            tenant_id=ticket.tenant_id, user_id=ticket.assignee_user_id,
            event_key=f"ticket:{ticket.id}:comment:{uuid.uuid4().hex}"[:180], notification_type="ticket_comment",
            title="Seguimiento en ticket",
            message=f"{_name(user)} comentó {ticket_folio(ticket)}: {payload.body}"[:300],
            route=f"/panel/tickets/{ticket.id}", is_read=False,
        ))
        recipients.add(ticket.assignee_user_id)
    db.commit()
    db.refresh(ticket)
    if recipients:
        background_tasks.add_task(dispatch_for_users, ticket.tenant_id, list(recipients))
    return _detail(ticket)
