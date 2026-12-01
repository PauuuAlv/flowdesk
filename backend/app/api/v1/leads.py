"""Leads (prospectos): seguimiento en el pipeline de prospectos y, al final, conversión
a cliente (con oportunidad opcional) o descarte con motivo (EPIC-007)."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.audit import record_event
from app.core.database import get_db
from app.models.activity import Activity
from app.models.client import Client
from app.models.crm_service import Lead
from app.models.opportunity import Opportunity
from app.models.opportunity_stage import OpportunityStage
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.crm_service import (
    ConvertLeadRequest, LeadPayload, LeadPipelineResponse, LeadResponse, LeadStageRequest, LeadStageResponse,
    LeadStatusRequest,
)
from app.security.permissions import require_permission
from app.services.access_control import get_user_permission_codes
from app.services.contact_service import ContactService
from app.services.pipelines import (
    LEAD_STATUS_BY_STAGE_TYPE, default_pipeline, lead_closing_stage, lead_stages, leads_pipeline, pipeline_or_404,
)

router = APIRouter()

STATUS_LABELS = {"open": "En seguimiento", "discarded": "Descartado", "converted": "Convertido"}


def active_user(db: Session, tenant_id, user_id: str | None, fallback: User) -> User:
    if not user_id:
        return fallback
    try:
        user_uuid = uuid.UUID(user_id)
    except ValueError as exc:
        raise HTTPException(404, "User not found") from exc
    user = db.query(User).filter(User.id == user_uuid, User.tenant_id == tenant_id, User.status == "active").first()
    if not user:
        raise HTTPException(404, "User not found")
    return user


def tenant_currency(db: Session, tenant_id) -> str:
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    return (tenant.currency if tenant else None) or "MXN"


def _activity_stats(db: Session, tenant_id, lead_ids) -> dict:
    """{lead_id: (actividades pendientes, próxima fecha)} para las tarjetas del pipeline."""
    if not lead_ids:
        return {}
    rows = (
        db.query(Activity.lead_id, func.count(Activity.id), func.min(Activity.scheduled_at))
        .filter(Activity.tenant_id == tenant_id, Activity.lead_id.in_(lead_ids), Activity.status == "pending")
        .group_by(Activity.lead_id)
        .all()
    )
    return {lead_id: (count, next_at) for lead_id, count, next_at in rows}


def _serialize(lead: Lead, stats: tuple | None = None) -> LeadResponse:
    pending, next_at = stats or (0, None)
    return LeadResponse(
        id=str(lead.id), full_name=lead.full_name, company_name=lead.company_name, email=lead.email,
        phone=lead.phone, job_title=lead.job_title, source=lead.source, status=lead.status,
        stage_id=str(lead.stage_id) if lead.stage_id else None,
        stage_name=lead.stage.name if lead.stage else None,
        stage_color=lead.stage.color if lead.stage else None,
        stage_type=lead.stage.stage_type if lead.stage else None,
        owner_user_id=str(lead.owner_user_id), owner_name=lead.owner.full_name or lead.owner.email,
        estimated_amount=lead.estimated_amount, currency=lead.currency, notes=lead.notes,
        discard_reason=lead.discard_reason, converted_at=lead.converted_at,
        converted_client_id=str(lead.converted_client_id) if lead.converted_client_id else None,
        converted_opportunity_id=str(lead.converted_opportunity_id) if lead.converted_opportunity_id else None,
        pending_activities=pending, next_activity_at=next_at,
        created_at=lead.created_at, updated_at=lead.updated_at,
    )


def _one(db: Session, lead: Lead) -> LeadResponse:
    return _serialize(lead, _activity_stats(db, lead.tenant_id, [lead.id]).get(lead.id))


def _get(db: Session, tenant_id, lead_id) -> Lead:
    lead = db.query(Lead).filter(Lead.id == lead_id, Lead.tenant_id == tenant_id).first()
    if not lead:
        raise HTTPException(404, "Lead not found")
    return lead


def _first_open_stage(db: Session, tenant_id) -> OpportunityStage:
    stage = next((s for s in lead_stages(db, leads_pipeline(db, tenant_id)) if s.stage_type == "normal"), None)
    if not stage:
        raise HTTPException(409, {"code": "NO_STAGE", "message": "El pipeline de prospectos no tiene etapas abiertas."})
    return stage


def _set_stage(lead: Lead, stage: OpportunityStage) -> None:
    lead.stage_id = stage.id
    lead.stage = stage
    lead.status = LEAD_STATUS_BY_STAGE_TYPE[stage.stage_type]


@router.get("/pipeline", response_model=LeadPipelineResponse)
def get_pipeline(db: Session = Depends(get_db), user: User = Depends(require_permission("leads.view"))):
    """El pipeline de prospectos de la empresa con sus etapas activas (columnas del tablero)."""
    pipeline = leads_pipeline(db, user.tenant_id)
    stages = lead_stages(db, pipeline)
    db.commit()
    return LeadPipelineResponse(
        id=str(pipeline.id), name=pipeline.name, description=pipeline.description, color=pipeline.color,
        stages=[
            LeadStageResponse(id=str(s.id), key=s.key, name=s.name, stage_type=s.stage_type, position=s.position, color=s.color)
            for s in stages
        ],
    )


@router.get("", response_model=list[LeadResponse])
def list_leads(
    search: str | None = Query(default=None, max_length=120),
    lead_status: str | None = Query(default=None, alias="status", pattern="^(open|discarded|converted)$"),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("leads.view")),
):
    query = db.query(Lead).filter(Lead.tenant_id == user.tenant_id)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(or_(Lead.full_name.ilike(term), Lead.company_name.ilike(term), Lead.email.ilike(term)))
    if lead_status:
        query = query.filter(Lead.status == lead_status)
    leads = query.order_by(Lead.created_at.desc()).limit(1000).all()
    stats = _activity_stats(db, user.tenant_id, [x.id for x in leads])
    return [_serialize(x, stats.get(x.id)) for x in leads]


@router.post("", response_model=LeadResponse, status_code=status.HTTP_201_CREATED)
def create_lead(payload: LeadPayload, db: Session = Depends(get_db), user: User = Depends(require_permission("leads.create"))):
    owner = active_user(db, user.tenant_id, payload.owner_user_id, user)
    lead = Lead(
        tenant_id=user.tenant_id, owner_user_id=owner.id,
        currency=payload.currency or tenant_currency(db, user.tenant_id),
        **payload.model_dump(exclude={"owner_user_id", "currency"}),
    )
    _set_stage(lead, _first_open_stage(db, user.tenant_id))
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return _one(db, lead)


@router.get("/{lead_id}", response_model=LeadResponse)
def get_lead(lead_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_permission("leads.view"))):
    return _one(db, _get(db, user.tenant_id, lead_id))


@router.patch("/{lead_id}", response_model=LeadResponse)
def update_lead(
    lead_id: uuid.UUID, payload: LeadPayload,
    db: Session = Depends(get_db), user: User = Depends(require_permission("leads.update")),
):
    lead = _get(db, user.tenant_id, lead_id)
    if lead.status == "converted":
        raise HTTPException(409, {"code": "LEAD_CONVERTED", "message": "El prospecto ya se convirtió en cliente."})
    owner = active_user(db, user.tenant_id, payload.owner_user_id, lead.owner)
    for key, value in payload.model_dump(exclude={"owner_user_id", "currency"}).items():
        setattr(lead, key, value)
    lead.owner_user_id = owner.id
    if payload.currency:
        lead.currency = payload.currency
    db.commit()
    db.refresh(lead)
    return _one(db, lead)


@router.post("/{lead_id}/stage", response_model=LeadResponse)
def change_stage(
    lead_id: uuid.UUID, payload: LeadStageRequest,
    db: Session = Depends(get_db), user: User = Depends(require_permission("leads.update")),
):
    """Mueve el prospecto a una etapa abierta del pipeline (también reactiva uno descartado).
    Para cerrar: convertir en cliente (`/convert`) o descartar con motivo (`/status`)."""
    lead = _get(db, user.tenant_id, lead_id)
    if lead.status == "converted":
        raise HTTPException(409, {"code": "LEAD_CONVERTED", "message": "El prospecto ya se convirtió en cliente."})
    pipeline = leads_pipeline(db, user.tenant_id)
    stage = next((s for s in lead_stages(db, pipeline) if str(s.id) == payload.stage_id), None)
    if not stage:
        raise HTTPException(404, {"code": "STAGE_NOT_FOUND", "message": "La etapa no existe en el pipeline de prospectos."})
    if stage.stage_type != "normal":
        raise HTTPException(409, {
            "code": "CLOSING_STAGE",
            "message": "Para cerrar el prospecto conviértelo en cliente o descártalo con su motivo.",
        })
    previous = lead.stage.name if lead.stage else STATUS_LABELS.get(lead.status, lead.status)
    _set_stage(lead, stage)
    lead.discard_reason = None
    record_event(
        db, "lead.stage", f"Movió el prospecto «{lead.full_name}» de {previous} a {stage.name}",
        tenant_id=user.tenant_id, entity="leads", entity_id=lead.id,
        details={"stage": stage.name, "from": previous},
    )
    db.commit()
    db.refresh(lead)
    return _one(db, lead)


@router.post("/{lead_id}/status", response_model=LeadResponse)
def change_status(
    lead_id: uuid.UUID, payload: LeadStatusRequest,
    db: Session = Depends(get_db), user: User = Depends(require_permission("leads.update")),
):
    """RF-025: descartar (con motivo; pasa a la etapa "Descartado") o reactivar (primera etapa)."""
    lead = _get(db, user.tenant_id, lead_id)
    if lead.status == "converted":
        raise HTTPException(409, {"code": "LEAD_CONVERTED", "message": "El prospecto ya se convirtió en cliente."})
    if payload.status == "discarded" and not payload.reason:
        raise HTTPException(422, {"code": "REASON_REQUIRED", "message": "Indica por qué se descarta."})
    if payload.status == "discarded":
        _set_stage(lead, lead_closing_stage(db, leads_pipeline(db, user.tenant_id), "lost"))
        lead.discard_reason = payload.reason
    else:
        _set_stage(lead, _first_open_stage(db, user.tenant_id))
        lead.discard_reason = None
    record_event(
        db, "lead.status",
        f"Cambió el prospecto «{lead.full_name}» a {STATUS_LABELS[payload.status]}"
        + (f": {payload.reason}" if payload.status == "discarded" else ""),
        tenant_id=user.tenant_id, entity="leads", entity_id=lead.id,
        details={"status": payload.status, "reason": payload.reason},
    )
    db.commit()
    db.refresh(lead)
    return _one(db, lead)


@router.post("/{lead_id}/convert", response_model=LeadResponse)
def convert_lead(
    lead_id: uuid.UUID, payload: ConvertLeadRequest,
    db: Session = Depends(get_db), user: User = Depends(require_permission("leads.convert")),
):
    """RF-026: convierte un lead calificado en Cliente (nuevo o existente) y
    Oportunidad en la primera etapa del pipeline, todo en una transacción."""
    lead = _get(db, user.tenant_id, lead_id)
    if lead.status == "converted":
        raise HTTPException(409, {"code": "LEAD_CONVERTED", "message": "El prospecto ya se convirtió."})
    if lead.status == "discarded":
        raise HTTPException(409, {"code": "LEAD_DISCARDED", "message": "Reactiva el prospecto antes de convertirlo."})
    permissions = set(get_user_permission_codes(user))

    if payload.client_id:
        try:
            client_uuid = uuid.UUID(payload.client_id)
        except ValueError as exc:
            raise HTTPException(404, "Client not found") from exc
        client = db.query(Client).filter(Client.id == client_uuid, Client.tenant_id == user.tenant_id).first()
        if not client:
            raise HTTPException(404, "Client not found")
    else:
        if "clients.create" not in permissions:
            raise HTTPException(403, {"code": "FORBIDDEN", "message": "No tienes permiso para crear clientes."})
        email = str(payload.email).lower()
        if db.query(Client.id).filter(Client.tenant_id == user.tenant_id, func.lower(Client.email) == email).first():
            raise HTTPException(409, {"code": "CLIENT_EMAIL_EXISTS", "message": "Ya existe un cliente con ese correo; elígelo de la lista."})
        client = Client(
            tenant_id=user.tenant_id, company_name=payload.company_name, contact_name=payload.contact_name,
            email=email, phone=payload.phone, tax_id=payload.tax_id, status="active",
            notes=f"Cliente creado desde el prospecto {lead.full_name}.",
        )
        db.add(client)
        db.flush()
        ContactService(db).sync_primary_from_client(user.tenant_id, client)

    opportunity = None
    if payload.create_opportunity:
        if "opportunities.create" not in permissions:
            raise HTTPException(403, {"code": "FORBIDDEN", "message": "No tienes permiso para crear oportunidades."})
        pipeline = (
            pipeline_or_404(db, user.tenant_id, payload.pipeline_id, active_only=True, kind="sales")
            if payload.pipeline_id else default_pipeline(db, user.tenant_id)
        )
        stage = (
            db.query(OpportunityStage)
            .filter(
                OpportunityStage.tenant_id == user.tenant_id, OpportunityStage.pipeline_id == pipeline.id,
                OpportunityStage.is_active.is_(True), OpportunityStage.stage_type == "normal",
            )
            .order_by(OpportunityStage.position)
            .first()
        )
        if not stage:
            raise HTTPException(409, {"code": "NO_STAGE", "message": "El pipeline no tiene etapas abiertas."})
        opportunity = Opportunity(
            tenant_id=user.tenant_id, client_id=client.id, pipeline_id=pipeline.id, owner_user_id=lead.owner_user_id,
            name=payload.opportunity_name, amount=payload.amount if payload.amount is not None else (lead.estimated_amount or 0),
            currency=payload.currency or lead.currency, stage=stage.key, probability=stage.default_probability,
            expected_close_date=payload.expected_close_date, notes=lead.notes,
        )
        db.add(opportunity)
        db.flush()
        from app.api.v1.opportunities import _history_entry
        _history_entry(db, item=opportunity, from_stage=None, current_user=user, note=f"Creada desde el prospecto {lead.full_name}")

    # Las actividades del prospecto pasan al cliente (conservan el vínculo al prospecto).
    db.query(Activity).filter(Activity.tenant_id == user.tenant_id, Activity.lead_id == lead.id).update(
        {Activity.client_id: client.id}, synchronize_session=False)

    _set_stage(lead, lead_closing_stage(db, leads_pipeline(db, user.tenant_id), "won"))
    lead.discard_reason = None
    lead.converted_at = datetime.now(timezone.utc)
    lead.converted_client_id = client.id
    lead.converted_opportunity_id = opportunity.id if opportunity else None
    record_event(
        db, "lead.converted",
        f"Convirtió el prospecto «{lead.full_name}» en el cliente {client.company_name}"
        + (f" y la oportunidad «{opportunity.name}»" if opportunity else ""),
        tenant_id=user.tenant_id, entity="leads", entity_id=lead.id,
        details={"client_id": str(client.id), "opportunity_id": str(opportunity.id) if opportunity else None},
    )
    db.commit()
    db.refresh(lead)
    return _one(db, lead)
