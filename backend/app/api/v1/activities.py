import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.security.user_auth import get_current_user
from app.models.activity import Activity
from app.models.client import Client
from app.models.crm_service import Lead
from app.models.opportunity import Opportunity
from app.models.user import User
from app.schemas.activity import ActivityReminderResponse, ActivityResponse, SaveActivityRequest, UpdateActivityRemindersRequest, UpdateActivityStatusRequest
from app.services.access_control import get_user_permission_codes
from app.services.activity_reminders import apply_reminders
from app.services.notifications import notify_activity_assignment
from app.services.web_push import dispatch_for_users

router = APIRouter()

# Con cualquiera de estos permisos se ven las actividades de los demás
# (las asignadas a uno mismo se ven siempre, sin permiso).
VIEW_ALL_PERMISSIONS = {"activities.view", "activities.create", "activities.update"}


def _get(activity_id: uuid.UUID, tenant_id, db: Session) -> Activity:
    item = db.query(Activity).filter(Activity.id == activity_id, Activity.tenant_id == tenant_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Activity not found")
    return item


def _relations(payload: SaveActivityRequest, tenant_id, db: Session):
    """Valida cliente/prospecto, responsable y oportunidad. Devuelve (client, lead, owner, opportunity)."""
    try:
        client_id = uuid.UUID(payload.client_id) if payload.client_id else None
        lead_id = uuid.UUID(payload.lead_id) if payload.lead_id else None
        owner_id = uuid.UUID(payload.owner_user_id)
        opportunity_id = uuid.UUID(payload.opportunity_id) if payload.opportunity_id else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid identifier") from exc
    client = lead = opportunity = None
    if client_id:
        client = db.query(Client).filter(Client.id == client_id, Client.tenant_id == tenant_id).first()
        if not client: raise HTTPException(status_code=404, detail="Client not found")
    if lead_id:
        lead = db.query(Lead).filter(Lead.id == lead_id, Lead.tenant_id == tenant_id).first()
        if not lead: raise HTTPException(status_code=404, detail="Lead not found")
        if opportunity_id:
            raise HTTPException(status_code=409, detail="A lead activity cannot have an opportunity")
    owner = db.query(User).filter(User.id == owner_id, User.tenant_id == tenant_id, User.status == "active").first()
    if not owner: raise HTTPException(status_code=404, detail="Owner not found")
    if opportunity_id:
        opportunity = db.query(Opportunity).filter(Opportunity.id == opportunity_id, Opportunity.tenant_id == tenant_id).first()
        if not opportunity: raise HTTPException(status_code=404, detail="Opportunity not found")
        if opportunity.client_id != client_id:
            raise HTTPException(status_code=409, detail="Opportunity does not belong to client")
    return client, lead, owner, opportunity


def _can_view_all(user: User) -> bool:
    """Ver las actividades de los demás: permiso de ver, crear o editar actividades."""
    return bool(VIEW_ALL_PERMISSIONS & set(get_user_permission_codes(user)))


def _check_visible(item: Activity, user: User) -> None:
    """Las propias siempre; las del equipo con permiso; las de un prospecto, a quien ve prospectos."""
    codes = set(get_user_permission_codes(user))
    if item.owner_user_id == user.id or VIEW_ALL_PERMISSIONS & codes or (item.lead_id and "leads.view" in codes):
        return
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Activity not found")


def _check_can_save(payload: SaveActivityRequest, user: User, action: str) -> None:
    """Crear/editar: permiso de actividades; las de prospectos también con permiso de editar prospectos."""
    codes = set(get_user_permission_codes(user))
    if f"activities.{action}" in codes or (payload.lead_id and "leads.update" in codes):
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")


def _serialize(item: Activity) -> ActivityResponse:
    return ActivityResponse(id=str(item.id),client_id=str(item.client_id) if item.client_id else None,
        client_name=item.subject_name,lead_id=str(item.lead_id) if item.lead_id else None,
        lead_name=item.lead.full_name if item.lead else None,
        opportunity_id=str(item.opportunity_id) if item.opportunity_id else None,
        opportunity_name=item.opportunity.name if item.opportunity else None,
        pipeline_id=str(item.opportunity.pipeline_id) if item.opportunity else None,
        pipeline_name=item.opportunity.pipeline.name if item.opportunity else None,
        pipeline_color=item.opportunity.pipeline.color if item.opportunity else None,
        owner_user_id=str(item.owner_user_id),
        owner_name=item.owner.full_name or item.owner.email,activity_type=item.activity_type,title=item.title,
        description=item.description,scheduled_at=item.scheduled_at,status=item.status,completed_at=item.completed_at,
        reminders=[ActivityReminderResponse(id=str(r.id),minutes_before=r.minutes_before,fixed_at=r.fixed_at,remind_at=r.remind_at,
            sent_at=r.sent_at) for r in item.reminders],
        created_at=item.created_at,updated_at=item.updated_at)


def _snapshot(item: Activity) -> tuple:
    """Campos editables, para saber si una edición cambió algo."""
    return (item.client_id,item.lead_id,item.opportunity_id,item.owner_user_id,item.activity_type,item.title,
        item.description,item.scheduled_at,item.status)


def _notify(db: Session, background_tasks: BackgroundTasks, actor: User, item: Activity,
            previous_owner_id=None, changed: bool = True) -> None:
    """Avisa en el panel a los responsables afectados y les envía Web Push al momento."""
    recipients=notify_activity_assignment(db,actor,item,previous_owner_id,changed)
    if recipients:
        db.commit()
        background_tasks.add_task(dispatch_for_users,item.tenant_id,list(recipients))


@router.get("", response_model=list[ActivityResponse])
def list_activities(
    scope: Literal["mine", "all"] = Query(default="mine"),
    lead_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Por defecto, las actividades asignadas al usuario (no requiere permiso).
    `scope=all` (las del equipo) requiere permiso de ver o editar actividades.
    `lead_id`: actividades de un prospecto, para quien puede ver prospectos."""
    query=db.query(Activity).filter(Activity.tenant_id==current_user.tenant_id)
    if lead_id:
        codes=set(get_user_permission_codes(current_user))
        if "leads.view" not in codes and not VIEW_ALL_PERMISSIONS & codes:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,detail="Insufficient permissions")
        query=query.filter(Activity.lead_id==lead_id)
    elif scope=="all":
        if not _can_view_all(current_user):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,detail="Insufficient permissions")
    else:
        query=query.filter(Activity.owner_user_id==current_user.id)
    items=query.order_by(Activity.scheduled_at.asc()).all()
    return [_serialize(item) for item in items]


@router.post("", response_model=ActivityResponse, status_code=status.HTTP_201_CREATED)
def create_activity(payload: SaveActivityRequest, background_tasks: BackgroundTasks, db: Session=Depends(get_db), current_user: User=Depends(get_current_user)):
    _check_can_save(payload,current_user,"create")
    client,lead,owner,opportunity=_relations(payload,current_user.tenant_id,db)
    item=Activity(tenant_id=current_user.tenant_id,client_id=client.id if client else None,lead_id=lead.id if lead else None,
        owner_user_id=owner.id,opportunity_id=opportunity.id if opportunity else None,
        **payload.model_dump(exclude={"client_id","lead_id","owner_user_id","opportunity_id","reminders"}))
    db.add(item);apply_reminders(item,payload.reminders);db.commit();db.refresh(item)
    _notify(db,background_tasks,current_user,item)
    return _serialize(item)


@router.get("/{activity_id}", response_model=ActivityResponse)
def get_activity(activity_id:uuid.UUID,db:Session=Depends(get_db),current_user:User=Depends(get_current_user)):
    item=_get(activity_id,current_user.tenant_id,db)
    _check_visible(item,current_user)
    return _serialize(item)


@router.patch("/{activity_id}", response_model=ActivityResponse)
def update_activity(activity_id:uuid.UUID,payload:SaveActivityRequest,background_tasks:BackgroundTasks,db:Session=Depends(get_db),current_user:User=Depends(get_current_user)):
    item=_get(activity_id,current_user.tenant_id,db)
    codes=set(get_user_permission_codes(current_user))
    if "activities.update" not in codes and not (item.lead_id and payload.lead_id and "leads.update" in codes):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,detail="Insufficient permissions")
    client,lead,owner,opportunity=_relations(payload,current_user.tenant_id,db)
    previous_owner_id=item.owner_user_id;before=_snapshot(item)
    for key,value in payload.model_dump(exclude={"client_id","lead_id","owner_user_id","opportunity_id","reminders"}).items():setattr(item,key,value)
    item.client_id=client.id if client else None;item.lead_id=lead.id if lead else None
    item.owner_user_id=owner.id;item.opportunity_id=opportunity.id if opportunity else None
    changed=_snapshot(item)!=before
    apply_reminders(item,payload.reminders)
    db.commit();db.refresh(item)
    _notify(db,background_tasks,current_user,item,previous_owner_id,changed)
    return _serialize(item)


@router.put("/{activity_id}/reminders", response_model=ActivityResponse)
def update_activity_reminders(activity_id:uuid.UUID,payload:UpdateActivityRemindersRequest,db:Session=Depends(get_db),current_user:User=Depends(get_current_user)):
    """Recordatorios de la actividad. Los puede gestionar su responsable aunque
    no tenga permiso de editar actividades, o quien sí tenga ese permiso."""
    item=_get(activity_id,current_user.tenant_id,db)
    if item.owner_user_id!=current_user.id and "activities.update" not in get_user_permission_codes(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,detail="Only the activity owner can manage its reminders")
    apply_reminders(item,payload.reminders)
    db.commit();db.refresh(item);return _serialize(item)


@router.patch("/{activity_id}/status", response_model=ActivityResponse)
def update_activity_status(activity_id:uuid.UUID,payload:UpdateActivityStatusRequest,background_tasks:BackgroundTasks,db:Session=Depends(get_db),current_user:User=Depends(get_current_user)):
    """Completar/cancelar/reabrir: con permiso, o el responsable sus propias actividades."""
    item=_get(activity_id,current_user.tenant_id,db)
    if item.owner_user_id!=current_user.id and "activities.complete" not in get_user_permission_codes(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,detail="Insufficient permissions")
    changed=item.status!=payload.status;item.status=payload.status
    item.completed_at=datetime.now(timezone.utc) if payload.status=="completed" else None
    db.commit();db.refresh(item)
    _notify(db,background_tasks,current_user,item,item.owner_user_id,changed)
    return _serialize(item)
