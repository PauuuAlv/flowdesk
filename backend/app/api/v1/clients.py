import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.client import Client
from app.models.user import User
from app.repositories.client_repository import ClientRepository
from app.schemas.client import (
    ClientResponse,
    CreateClientRequest,
    UpdateClientRequest,
    UpdateClientStatusRequest,
)
from app.security.permissions import require_permission
from app.services.contact_service import ContactService
from app.services.saas_limits import ensure_tenant_capacity

router = APIRouter()


def _serialize(client: Client) -> ClientResponse:
    return ClientResponse(
        id=str(client.id),
        company_name=client.company_name,
        contact_name=client.contact_name,
        email=client.email,
        phone=client.phone,
        tax_id=client.tax_id,
        payment_terms=client.payment_terms or "cash",
        credit_days=client.credit_days or 0,
        status=client.status,
        notes=client.notes,
        created_at=client.created_at,
        updated_at=client.updated_at,
    )


def _client_or_404(repository: ClientRepository, tenant_id, client_id: uuid.UUID) -> Client:
    client = repository.get(tenant_id, client_id)
    if not client:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client not found")
    return client


@router.get("", response_model=list[ClientResponse])
def list_clients(
    search: str | None = Query(default=None, max_length=120),
    client_status: str | None = Query(default=None, alias="status", pattern="^(active|inactive)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("clients.view")),
):
    ensure_tenant_capacity(db, current_user.tenant_id, "clients")
    repository = ClientRepository(db)
    return [
        _serialize(client)
        for client in repository.list_filtered(
            current_user.tenant_id, search=search, status=client_status
        )
    ]


@router.post("", response_model=ClientResponse, status_code=status.HTTP_201_CREATED)
def create_client(
    payload: CreateClientRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("clients.create")),
):
    repository = ClientRepository(db)
    if repository.find_by_email(current_user.tenant_id, str(payload.email)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Client email already exists")
    client = Client(
        tenant_id=current_user.tenant_id,
        company_name=payload.company_name,
        contact_name=payload.contact_name,
        email=str(payload.email),
        phone=payload.phone,
        tax_id=payload.tax_id,
        payment_terms=payload.payment_terms,
        credit_days=payload.credit_days if payload.payment_terms == "credit" else 0,
        notes=payload.notes,
        status="active",
    )
    db.add(client)
    try:
        db.flush()
        ContactService(db).sync_primary_from_client(current_user.tenant_id, client)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Client email already exists")
    db.refresh(client)
    return _serialize(client)


@router.get("/{client_id}", response_model=ClientResponse)
def get_client(
    client_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("clients.view")),
):
    return _serialize(_client_or_404(ClientRepository(db), current_user.tenant_id, client_id))


@router.patch("/{client_id}", response_model=ClientResponse)
def update_client(
    client_id: uuid.UUID,
    payload: UpdateClientRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("clients.update")),
):
    repository = ClientRepository(db)
    client = _client_or_404(repository, current_user.tenant_id, client_id)
    duplicate = repository.find_by_email(current_user.tenant_id, str(payload.email))
    if duplicate and duplicate.id != client.id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Client email already exists")
    for field, value in payload.model_dump().items():
        setattr(client, field, value)
    if client.payment_terms != "credit":
        client.credit_days = 0
    ContactService(db).sync_primary_from_client(current_user.tenant_id, client)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Client email already exists")
    db.refresh(client)
    return _serialize(client)


@router.patch("/{client_id}/status", response_model=ClientResponse)
def update_client_status(
    client_id: uuid.UUID,
    payload: UpdateClientStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("clients.delete")),
):
    client = _client_or_404(ClientRepository(db), current_user.tenant_id, client_id)
    client.status = payload.status
    db.commit()
    db.refresh(client)
    return _serialize(client)


@router.get("/{client_id}/history")
def client_history(
    client_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("clients.view")),
) -> dict:
    """RF-016: historial resumido del cliente. Cada sección solo se incluye si
    el usuario tiene permiso de ver ese módulo."""
    from app.api.v1.contracts import effective_status, folio as contract_folio
    from app.api.v1.tickets import ticket_folio
    from app.models.activity import Activity
    from app.models.contact import Contact
    from app.models.crm_service import Contract, Ticket
    from app.models.opportunity import Opportunity
    from app.models.quote import Quote
    from app.services import payables
    from app.services.access_control import get_user_permission_codes

    client = _client_or_404(ClientRepository(db), current_user.tenant_id, client_id)
    allowed = set(get_user_permission_codes(current_user))
    today = payables.local_today()
    result: dict = {"client_id": str(client.id)}

    def scoped(model):
        return db.query(model).filter(model.tenant_id == current_user.tenant_id, model.client_id == client.id)

    result["contacts"] = scoped(Contact).count()
    if "opportunities.view" in allowed:
        rows = scoped(Opportunity).filter(Opportunity.archived_at.is_(None)).order_by(Opportunity.created_at.desc()).limit(10).all()
        result["opportunities"] = [
            {"id": str(o.id), "name": o.name, "stage": o.stage, "amount": str(o.amount), "currency": o.currency,
             "closed": o.closed_at is not None, "date": o.created_at.date().isoformat()}
            for o in rows
        ]
    if "quotes.view" in allowed:
        rows = scoped(Quote).order_by(Quote.issue_date.desc()).limit(10).all()
        result["quotes"] = [
            {"id": str(q.id), "folio": f"{q.prefix or 'COT'}-{q.issue_date.year}-{q.sequence:04d}", "status": q.status,
             "total": str(q.total), "currency": q.currency, "date": q.issue_date.isoformat()}
            for q in rows
        ]
    if "contracts.view" in allowed:
        rows = scoped(Contract).order_by(Contract.end_date.desc()).limit(10).all()
        result["contracts"] = [
            {"id": str(c.id), "folio": contract_folio(c), "title": c.title, "status": effective_status(c, today),
             "end_date": c.end_date.isoformat(), "amount": str(c.amount), "currency": c.currency}
            for c in rows
        ]
    if "tickets.view" in allowed:
        rows = scoped(Ticket).order_by(Ticket.created_at.desc()).limit(10).all()
        result["tickets"] = [
            {"id": str(t.id), "folio": ticket_folio(t), "title": t.title, "status": t.status, "priority": t.priority,
             "date": t.created_at.date().isoformat()}
            for t in rows
        ]
    if "activities.view" in allowed:
        rows = scoped(Activity).order_by(Activity.scheduled_at.desc()).limit(10).all()
        result["activities"] = [
            {"id": str(a.id), "title": a.title, "type": a.activity_type, "status": a.status,
             "date": a.scheduled_at.isoformat()}
            for a in rows
        ]
    return result
