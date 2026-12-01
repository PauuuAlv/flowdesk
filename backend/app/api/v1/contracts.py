"""Contratos (EPIC-014) y renovaciones (EPIC-015)."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.v1.leads import active_user, tenant_currency
from app.core.audit import record_event
from app.core.database import get_db
from app.models.client import Client
from app.models.crm_service import Contract, Renewal
from app.models.quote import Quote
from app.models.user import User
from app.schemas.crm_service import (
    CancelRequest,
    CompleteRenewalRequest,
    ContractPayload,
    ContractResponse,
    RenewalResponse,
    StartRenewalRequest,
)
from app.security.permissions import require_permission
from app.services import payables

router = APIRouter()
renewals_router = APIRouter()


def folio(contract: Contract) -> str:
    return f"{contract.prefix or 'CTR'}-{contract.start_date.year}-{contract.sequence:04d}"


def _quote_folio(quote: Quote | None) -> str | None:
    return f"{quote.prefix or 'COT'}-{quote.issue_date.year}-{quote.sequence:04d}" if quote else None


def effective_status(contract: Contract, today) -> str:
    if contract.status != "active":
        return contract.status
    days = (contract.end_date - today).days
    if days < 0:
        return "expired"
    return "expiring" if days <= contract.renewal_notice_days else "active"


def _links(db: Session, contract: Contract) -> tuple[str | None, str | None]:
    renewed_by = db.query(Contract.id).filter(Contract.renewed_from_id == contract.id).first()
    open_renewal = db.query(Renewal.id).filter(Renewal.contract_id == contract.id, Renewal.status == "in_progress").first()
    return (str(renewed_by[0]) if renewed_by else None, str(open_renewal[0]) if open_renewal else None)


def serialize(db: Session, contract: Contract, today=None) -> ContractResponse:
    today = today or payables.local_today()
    renewed_by, open_renewal = _links(db, contract)
    return ContractResponse(
        id=str(contract.id), folio=folio(contract), client_id=str(contract.client_id),
        client_name=contract.client.company_name, quote_id=str(contract.quote_id) if contract.quote_id else None,
        quote_folio=_quote_folio(contract.quote), owner_user_id=str(contract.owner_user_id),
        owner_name=contract.owner.full_name or contract.owner.email, title=contract.title,
        start_date=contract.start_date, end_date=contract.end_date, amount=contract.amount, currency=contract.currency,
        billing_frequency=contract.billing_frequency, renewal_notice_days=contract.renewal_notice_days,
        auto_renew=contract.auto_renew, terms=contract.terms, status=contract.status,
        effective_status=effective_status(contract, today), days_to_end=(contract.end_date - today).days,
        cancel_reason=contract.cancel_reason,
        renewed_from_id=str(contract.renewed_from_id) if contract.renewed_from_id else None,
        renewed_by_id=renewed_by, open_renewal_id=open_renewal, created_at=contract.created_at,
    )


def get_contract(db: Session, tenant_id, contract_id) -> Contract:
    contract = db.query(Contract).filter(Contract.id == contract_id, Contract.tenant_id == tenant_id).first()
    if not contract:
        raise HTTPException(404, "Contract not found")
    return contract


def _next_sequence(db: Session, tenant_id) -> int:
    return (db.query(func.max(Contract.sequence)).filter(Contract.tenant_id == tenant_id).scalar() or 0) + 1


def _client_and_quote(db: Session, tenant_id, payload: ContractPayload) -> tuple[Client, Quote | None]:
    try:
        client_uuid = uuid.UUID(payload.client_id)
        quote_uuid = uuid.UUID(payload.quote_id) if payload.quote_id else None
    except ValueError as exc:
        raise HTTPException(404, "Related record not found") from exc
    client = db.query(Client).filter(Client.id == client_uuid, Client.tenant_id == tenant_id).first()
    if not client:
        raise HTTPException(404, "Client not found")
    quote = None
    if quote_uuid:
        quote = db.query(Quote).filter(Quote.id == quote_uuid, Quote.tenant_id == tenant_id).first()
        if not quote:
            raise HTTPException(404, "Quote not found")
        if quote.status != "accepted":
            raise HTTPException(409, {"code": "QUOTE_NOT_ACCEPTED", "message": "Solo se generan contratos de cotizaciones aceptadas."})
        if quote.client_id != client.id:
            raise HTTPException(409, {"code": "CLIENT_MISMATCH", "message": "La cotización es de otro cliente."})
    return client, quote


# --- Contratos --------------------------------------------------------------------

@router.get("", response_model=list[ContractResponse])
def list_contracts(
    client_id: uuid.UUID | None = None,
    quote_id: uuid.UUID | None = None,
    contract_status: str | None = Query(default=None, alias="status", pattern="^(active|cancelled|renewed)$"),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("contracts.view")),
):
    query = db.query(Contract).filter(Contract.tenant_id == user.tenant_id)
    if client_id:
        query = query.filter(Contract.client_id == client_id)
    if quote_id:
        query = query.filter(Contract.quote_id == quote_id)
    if contract_status:
        query = query.filter(Contract.status == contract_status)
    today = payables.local_today()
    return [serialize(db, c, today) for c in query.order_by(Contract.end_date.asc()).limit(1000).all()]


@router.post("", response_model=ContractResponse, status_code=status.HTTP_201_CREATED)
def create_contract(payload: ContractPayload, db: Session = Depends(get_db), user: User = Depends(require_permission("contracts.create"))):
    """RF-043/044: contrato desde una cotización aceptada (o directo), con
    fechas, monto y condiciones."""
    client, quote = _client_and_quote(db, user.tenant_id, payload)
    owner = active_user(db, user.tenant_id, payload.owner_user_id, quote.owner if quote else user)
    contract = Contract(
        tenant_id=user.tenant_id, sequence=_next_sequence(db, user.tenant_id), prefix="CTR",
        client_id=client.id, quote_id=quote.id if quote else None, owner_user_id=owner.id,
        title=payload.title, start_date=payload.start_date, end_date=payload.end_date, amount=payload.amount,
        currency=payload.currency or (quote.currency if quote else tenant_currency(db, user.tenant_id)),
        billing_frequency=payload.billing_frequency, renewal_notice_days=payload.renewal_notice_days,
        auto_renew=payload.auto_renew, terms=payload.terms, status="active",
    )
    db.add(contract)
    db.flush()
    record_event(
        db, "contract.created", f"Generó el contrato {folio(contract)} «{contract.title}» para {client.company_name}",
        tenant_id=user.tenant_id, entity="contracts", entity_id=contract.id,
        details={"quote": _quote_folio(quote)},
    )
    db.commit()
    db.refresh(contract)
    return serialize(db, contract)


@router.get("/{contract_id}", response_model=ContractResponse)
def get_one(contract_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_permission("contracts.view"))):
    return serialize(db, get_contract(db, user.tenant_id, contract_id))


@router.patch("/{contract_id}", response_model=ContractResponse)
def update_contract(
    contract_id: uuid.UUID, payload: ContractPayload,
    db: Session = Depends(get_db), user: User = Depends(require_permission("contracts.update")),
):
    contract = get_contract(db, user.tenant_id, contract_id)
    if contract.status != "active":
        raise HTTPException(409, {"code": "CONTRACT_CLOSED", "message": "Solo se editan contratos activos."})
    client, quote = _client_and_quote(db, user.tenant_id, payload)
    owner = active_user(db, user.tenant_id, payload.owner_user_id, contract.owner)
    for key in ("title", "start_date", "end_date", "amount", "billing_frequency", "renewal_notice_days", "auto_renew", "terms"):
        setattr(contract, key, getattr(payload, key))
    contract.client_id, contract.quote_id, contract.owner_user_id = client.id, quote.id if quote else None, owner.id
    if payload.currency:
        contract.currency = payload.currency
    db.commit()
    db.refresh(contract)
    return serialize(db, contract)


@router.post("/{contract_id}/cancel", response_model=ContractResponse)
def cancel_contract(
    contract_id: uuid.UUID, payload: CancelRequest,
    db: Session = Depends(get_db), user: User = Depends(require_permission("contracts.update")),
):
    contract = get_contract(db, user.tenant_id, contract_id)
    if contract.status != "active":
        raise HTTPException(409, {"code": "CONTRACT_CLOSED", "message": "El contrato ya no está activo."})
    contract.status = "cancelled"
    contract.cancel_reason = payload.reason
    db.query(Renewal).filter(Renewal.contract_id == contract.id, Renewal.status == "in_progress").update(
        {Renewal.status: "cancelled", Renewal.outcome_notes: "Contrato cancelado"}, synchronize_session=False
    )
    record_event(
        db, "contract.cancelled", f"Canceló el contrato {folio(contract)}: {payload.reason}",
        tenant_id=user.tenant_id, entity="contracts", entity_id=contract.id, details={"reason": payload.reason},
    )
    db.commit()
    db.refresh(contract)
    return serialize(db, contract)


# --- Renovaciones ----------------------------------------------------------------

def _renewal_response(contract: Contract, renewal: Renewal | None, today) -> RenewalResponse:
    return RenewalResponse(
        id=str(renewal.id) if renewal else None, contract_id=str(contract.id), contract_folio=folio(contract),
        contract_title=contract.title, client_id=str(contract.client_id), client_name=contract.client.company_name,
        end_date=contract.end_date, days_to_end=(contract.end_date - today).days, amount=contract.amount,
        currency=contract.currency,
        owner_name=(renewal.owner if renewal else contract.owner).full_name or (renewal.owner if renewal else contract.owner).email,
        status=renewal.status if renewal else "pending", notes=renewal.notes if renewal else None,
        outcome_notes=renewal.outcome_notes if renewal else None,
        new_contract_id=str(renewal.new_contract_id) if renewal and renewal.new_contract_id else None,
        completed_at=renewal.completed_at if renewal else None,
    )


@renewals_router.get("", response_model=list[RenewalResponse])
def list_renewals(db: Session = Depends(get_db), user: User = Depends(require_permission("contracts.view"))):
    """RF-046/048: pendientes (contratos activos dentro de su aviso, sin
    renovación en curso), en proceso, completadas y canceladas."""
    today = payables.local_today()
    result: list[RenewalResponse] = []
    renewals = db.query(Renewal).filter(Renewal.tenant_id == user.tenant_id).order_by(Renewal.created_at.desc()).all()
    # Un contrato con renovación (en curso, completada o descartada) ya no es "pendiente".
    with_renewal = {r.contract_id for r in renewals}
    contracts = db.query(Contract).filter(Contract.tenant_id == user.tenant_id, Contract.status == "active").all()
    for contract in contracts:
        if contract.id in with_renewal:
            continue
        if (contract.end_date - today).days <= contract.renewal_notice_days:
            result.append(_renewal_response(contract, None, today))
    result.sort(key=lambda r: r.end_date)
    result.extend(_renewal_response(r.contract, r, today) for r in renewals)
    return result


@router.post("/{contract_id}/renewals", response_model=RenewalResponse, status_code=status.HTTP_201_CREATED)
def start_renewal(
    contract_id: uuid.UUID, payload: StartRenewalRequest,
    db: Session = Depends(get_db), user: User = Depends(require_permission("contracts.update")),
):
    """RF-047: inicia la renovación de un contrato activo (queda "en proceso")."""
    contract = get_contract(db, user.tenant_id, contract_id)
    if contract.status != "active":
        raise HTTPException(409, {"code": "CONTRACT_CLOSED", "message": "Solo se renuevan contratos activos."})
    if db.query(Renewal.id).filter(Renewal.contract_id == contract.id, Renewal.status == "in_progress").first():
        raise HTTPException(409, {"code": "RENEWAL_IN_PROGRESS", "message": "Ya hay una renovación en proceso."})
    owner = active_user(db, user.tenant_id, payload.owner_user_id, contract.owner)
    renewal = Renewal(
        tenant_id=user.tenant_id, contract_id=contract.id, owner_user_id=owner.id, status="in_progress",
        notes=(payload.notes or "").strip() or None,
    )
    db.add(renewal)
    db.flush()
    record_event(
        db, "renewal.started", f"Inició la renovación del contrato {folio(contract)}",
        tenant_id=user.tenant_id, entity="renewals", entity_id=renewal.id,
    )
    db.commit()
    db.refresh(renewal)
    return _renewal_response(contract, renewal, payables.local_today())


def _renewal(db: Session, tenant_id, contract_id, renewal_id) -> tuple[Contract, Renewal]:
    contract = get_contract(db, tenant_id, contract_id)
    renewal = db.query(Renewal).filter(Renewal.id == renewal_id, Renewal.contract_id == contract.id).first()
    if not renewal:
        raise HTTPException(404, "Renewal not found")
    if renewal.status != "in_progress":
        raise HTTPException(409, {"code": "RENEWAL_CLOSED", "message": "La renovación ya se cerró."})
    return contract, renewal


@router.post("/{contract_id}/renewals/{renewal_id}/complete", response_model=ContractResponse)
def complete_renewal(
    contract_id: uuid.UUID, renewal_id: uuid.UUID, payload: CompleteRenewalRequest,
    db: Session = Depends(get_db), user: User = Depends(require_permission("contracts.update")),
):
    """Genera el contrato nuevo (mismas condiciones, fechas y monto nuevos);
    el anterior queda como "renovado"."""
    contract, renewal = _renewal(db, user.tenant_id, contract_id, renewal_id)
    new_contract = Contract(
        tenant_id=user.tenant_id, sequence=_next_sequence(db, user.tenant_id), prefix="CTR",
        client_id=contract.client_id, quote_id=contract.quote_id, owner_user_id=renewal.owner_user_id,
        title=payload.title or contract.title, start_date=payload.start_date, end_date=payload.end_date,
        amount=payload.amount, currency=contract.currency, billing_frequency=contract.billing_frequency,
        renewal_notice_days=contract.renewal_notice_days, auto_renew=contract.auto_renew,
        terms=payload.terms if payload.terms is not None else contract.terms, status="active",
        renewed_from_id=contract.id,
    )
    db.add(new_contract)
    db.flush()
    contract.status = "renewed"
    renewal.status = "completed"
    renewal.new_contract_id = new_contract.id
    renewal.completed_at = datetime.now(timezone.utc)
    renewal.outcome_notes = payload.notes
    record_event(
        db, "renewal.completed", f"Renovó el contrato {folio(contract)} con el contrato {folio(new_contract)}",
        tenant_id=user.tenant_id, entity="renewals", entity_id=renewal.id,
        details={"new_contract": folio(new_contract)},
    )
    db.commit()
    db.refresh(new_contract)
    return serialize(db, new_contract)


@router.post("/{contract_id}/renewals/{renewal_id}/cancel", response_model=RenewalResponse)
def cancel_renewal(
    contract_id: uuid.UUID, renewal_id: uuid.UUID, payload: CancelRequest,
    db: Session = Depends(get_db), user: User = Depends(require_permission("contracts.update")),
):
    """El cliente no renovará: la renovación se cierra con el motivo."""
    contract, renewal = _renewal(db, user.tenant_id, contract_id, renewal_id)
    renewal.status = "cancelled"
    renewal.outcome_notes = payload.reason
    renewal.completed_at = datetime.now(timezone.utc)
    record_event(
        db, "renewal.cancelled", f"Cerró sin renovar el contrato {folio(contract)}: {payload.reason}",
        tenant_id=user.tenant_id, entity="renewals", entity_id=renewal.id,
    )
    db.commit()
    db.refresh(renewal)
    return _renewal_response(contract, renewal, payables.local_today())
