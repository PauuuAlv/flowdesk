"""Documentos adjuntos a clientes, leads, oportunidades, contratos y tickets
(EPIC-017, RF-065 a RF-067)."""
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.audit import record_event
from app.core.database import get_db
from app.models.client import Client
from app.models.crm_service import Contract, Document, Lead, Ticket
from app.models.opportunity import Opportunity
from app.models.user import User
from app.schemas.crm_service import DocumentEntity, DocumentResponse
from app.security.permissions import require_permission
from app.services import file_storage
from app.services.access_control import get_user_permission_codes

router = APIRouter()

FOLDER = "documents"
MAX_PER_RECORD = 50
ENTITIES = {
    "client": (Client, "clients.view", "Cliente"),
    "lead": (Lead, "leads.view", "Prospecto"),
    "opportunity": (Opportunity, "opportunities.view", "Oportunidad"),
    "contract": (Contract, "contracts.view", "Contrato"),
    "ticket": (Ticket, "tickets.view", "Ticket"),
}


def _record(db: Session, user: User, entity_type: str, entity_id: uuid.UUID):
    """El registro debe existir en la empresa y el usuario debe poder verlo."""
    model, permission, _label = ENTITIES[entity_type]
    if permission not in get_user_permission_codes(user):
        raise HTTPException(403, {"code": "FORBIDDEN", "message": "No tienes permiso para ver ese registro."})
    record = db.query(model).filter(model.id == entity_id, model.tenant_id == user.tenant_id).first()
    if not record:
        raise HTTPException(404, "Record not found")
    return record


def _serialize(doc: Document) -> DocumentResponse:
    return DocumentResponse(
        id=str(doc.id), entity_type=doc.entity_type, entity_id=str(doc.entity_id), filename=doc.filename,
        content_type=doc.content_type, size=doc.size, description=doc.description,
        uploaded_by=(doc.uploaded_by.full_name or doc.uploaded_by.email) if doc.uploaded_by else None,
        created_at=doc.created_at,
    )


def _document(db: Session, user: User, document_id: uuid.UUID) -> Document:
    doc = db.query(Document).filter(Document.id == document_id, Document.tenant_id == user.tenant_id).first()
    if not doc:
        raise HTTPException(404, "Document not found")
    _record(db, user, doc.entity_type, doc.entity_id)
    return doc


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    entity_type: DocumentEntity = Query(...),
    entity_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents.view")),
):
    _record(db, user, entity_type, entity_id)
    docs = (
        db.query(Document)
        .filter(Document.tenant_id == user.tenant_id, Document.entity_type == entity_type, Document.entity_id == entity_id)
        .order_by(Document.created_at.desc())
        .all()
    )
    return [_serialize(d) for d in docs]


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    entity_type: DocumentEntity = Form(...),
    entity_id: uuid.UUID = Form(...),
    description: str | None = Form(default=None, max_length=300),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("documents.upload")),
):
    """RF-067: PDF, imágenes, Word, Excel, PowerPoint, TXT o CSV de hasta 10 MB,
    validando que el contenido corresponda al tipo."""
    _record(db, user, entity_type, entity_id)
    count = db.query(Document).filter(Document.entity_type == entity_type, Document.entity_id == entity_id).count()
    if count >= MAX_PER_RECORD:
        raise HTTPException(409, {"code": "TOO_MANY_DOCUMENTS", "message": f"Un registro admite hasta {MAX_PER_RECORD} documentos."})
    content, content_type, extension = await file_storage.read_validated(file, file_storage.DOCUMENT_TYPES)
    doc = Document(
        tenant_id=user.tenant_id, entity_type=entity_type, entity_id=entity_id,
        file_path=file_storage.save(FOLDER, user.tenant_id, entity_id, content, extension),
        filename=file_storage.clean_filename(file.filename, extension, "documento"), content_type=content_type,
        size=len(content), description=" ".join(description.split())[:300] if description and description.strip() else None,
        uploaded_by_user_id=user.id,
    )
    db.add(doc)
    db.flush()
    record_event(
        db, "document.uploaded", f"Subió el documento {doc.filename} ({ENTITIES[entity_type][2].lower()})",
        tenant_id=user.tenant_id, entity="documents", entity_id=doc.id,
        details={"entity_type": entity_type, "entity_id": str(entity_id), "size": len(content)},
    )
    db.commit()
    db.refresh(doc)
    return _serialize(doc)


@router.get("/{document_id}/file")
def download_document(
    document_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_permission("documents.view")),
):
    doc = _document(db, user, document_id)
    return file_storage.file_response(FOLDER, doc.file_path, doc.filename, doc.content_type)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_permission("documents.delete")),
):
    doc = _document(db, user, document_id)
    file_storage.delete(FOLDER, doc.file_path)
    record_event(
        db, "document.deleted", f"Eliminó el documento {doc.filename}",
        tenant_id=user.tenant_id, entity="documents", entity_id=doc.id,
    )
    db.delete(doc)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
