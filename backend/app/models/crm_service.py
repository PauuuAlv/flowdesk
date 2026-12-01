"""Leads, contratos, renovaciones, tickets y documentos adjuntos."""
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.models.base import BaseModel, TenantMixin


class Lead(BaseModel, TenantMixin):
    """Prospecto. Se le da seguimiento en el pipeline de prospectos (kind="leads")
    y al final se convierte en cliente o se descarta (con motivo).

    `stage_id` es su etapa en ese pipeline; `status` se deriva del tipo de etapa:
    open (etapa normal) | converted (won) | discarded (lost).
    """

    __tablename__ = "leads"

    full_name = Column(String(120), nullable=False, index=True)
    company_name = Column(String(120), nullable=True, index=True)
    email = Column(String(255), nullable=True, index=True)
    phone = Column(String(30), nullable=True)
    job_title = Column(String(120), nullable=True)
    # web | referral | phone | event | social | other
    source = Column(String(20), nullable=False, default="other", server_default="other")
    status = Column(String(20), nullable=False, default="open", server_default="open", index=True)
    stage_id = Column(UUID(as_uuid=True), ForeignKey("opportunity_stages.id"), nullable=True, index=True)
    owner_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    estimated_amount = Column(Numeric(14, 2), nullable=True)
    currency = Column(String(3), nullable=False, default="MXN", server_default="MXN")
    notes = Column(Text, nullable=True)
    discard_reason = Column(String(300), nullable=True)
    converted_at = Column(DateTime(timezone=True), nullable=True)
    converted_client_id = Column(UUID(as_uuid=True), ForeignKey("clients.id"), nullable=True)
    converted_opportunity_id = Column(UUID(as_uuid=True), ForeignKey("opportunities.id"), nullable=True)

    owner = relationship("User", lazy="joined")
    stage = relationship("OpportunityStage", lazy="joined")


class Contract(BaseModel, TenantMixin):
    """Acuerdo con el cliente, normalmente generado desde una cotización aceptada.

    Estado guardado: active | cancelled | renewed. "Vencido" se deriva cuando la
    fecha de fin ya pasó y sigue activo.
    """

    __tablename__ = "contracts"
    __table_args__ = (UniqueConstraint("tenant_id", "sequence", name="uq_contract_tenant_sequence"),)

    sequence = Column(Integer, nullable=False)
    prefix = Column(String(12), nullable=False, default="CTR", server_default="CTR")
    client_id = Column(UUID(as_uuid=True), ForeignKey("clients.id"), nullable=False, index=True)
    quote_id = Column(UUID(as_uuid=True), ForeignKey("quotes.id"), nullable=True, index=True)
    owner_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(160), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False, index=True)
    amount = Column(Numeric(14, 2), nullable=False, default=0)
    currency = Column(String(3), nullable=False, default="MXN", server_default="MXN")
    # one_time | monthly | quarterly | annual
    billing_frequency = Column(String(20), nullable=False, default="one_time", server_default="one_time")
    renewal_notice_days = Column(Integer, nullable=False, default=30, server_default="30")
    auto_renew = Column(Boolean, nullable=False, default=False, server_default="false")
    terms = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="active", server_default="active", index=True)
    cancel_reason = Column(String(300), nullable=True)
    renewed_from_id = Column(UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=True)

    client = relationship("Client", lazy="joined")
    quote = relationship("Quote", lazy="joined")
    owner = relationship("User", lazy="joined")


class Renewal(BaseModel, TenantMixin):
    """Seguimiento de la renovación de un contrato.

    in_progress → completed (genera el contrato nuevo) | cancelled (no se renovó).
    Los contratos por vencer sin renovación aparecen como "pendientes".
    """

    __tablename__ = "renewals"

    contract_id = Column(UUID(as_uuid=True), ForeignKey("contracts.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    status = Column(String(20), nullable=False, default="in_progress", server_default="in_progress", index=True)
    notes = Column(Text, nullable=True)
    outcome_notes = Column(String(300), nullable=True)
    new_contract_id = Column(UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    contract = relationship("Contract", foreign_keys=[contract_id], lazy="joined")
    owner = relationship("User", lazy="joined")


class Ticket(BaseModel, TenantMixin):
    """Solicitud de soporte de un cliente. open → in_progress → resolved → closed."""

    __tablename__ = "tickets"
    __table_args__ = (UniqueConstraint("tenant_id", "sequence", name="uq_ticket_tenant_sequence"),)

    sequence = Column(Integer, nullable=False)
    prefix = Column(String(12), nullable=False, default="TCK", server_default="TCK")
    client_id = Column(UUID(as_uuid=True), ForeignKey("clients.id"), nullable=False, index=True)
    contract_id = Column(UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=True, index=True)
    contact_id = Column(UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=True)
    title = Column(String(160), nullable=False)
    description = Column(Text, nullable=True)
    # support | incident | request | warranty | other
    category = Column(String(20), nullable=False, default="support", server_default="support")
    # low | normal | high | urgent
    priority = Column(String(10), nullable=False, default="normal", server_default="normal", index=True)
    status = Column(String(20), nullable=False, default="open", server_default="open", index=True)
    assignee_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True, index=True)
    reporter_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    due_date = Column(Date, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)

    client = relationship("Client", lazy="joined")
    contract = relationship("Contract", lazy="joined")
    contact = relationship("Contact", lazy="joined")
    assignee = relationship("User", foreign_keys=[assignee_user_id], lazy="joined")
    reporter = relationship("User", foreign_keys=[reporter_user_id], lazy="joined")
    comments = relationship(
        "TicketComment", cascade="all, delete-orphan", lazy="selectin", order_by="TicketComment.created_at"
    )


class TicketComment(BaseModel, TenantMixin):
    __tablename__ = "ticket_comments"

    ticket_id = Column(UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    body = Column(Text, nullable=False)
    # Nota interna (no se comparte con el cliente) o seguimiento normal.
    is_internal = Column(Boolean, nullable=False, default=False, server_default="false")
    # Cambio de estado que acompañó al comentario (para el historial).
    status_change = Column(String(40), nullable=True)

    user = relationship("User", lazy="joined")


class Document(BaseModel, TenantMixin):
    """Archivo adjunto a un cliente, lead, oportunidad, contrato o ticket."""

    __tablename__ = "documents"

    # client | lead | opportunity | contract | ticket
    entity_type = Column(String(20), nullable=False, index=True)
    entity_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    file_path = Column(String(255), nullable=False)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(120), nullable=False)
    size = Column(Integer, nullable=False)
    description = Column(String(300), nullable=True)
    uploaded_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    uploaded_by = relationship("User", lazy="joined")


class RefreshSession(BaseModel):
    """Refresh token con estado: cada uso lo rota por uno nuevo y el anterior
    queda revocado. Reusar uno revocado revoca toda la familia (posible robo)."""

    __tablename__ = "refresh_sessions"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    family_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    replaced_by_id = Column(UUID(as_uuid=True), nullable=True)
    user_agent = Column(String(255), nullable=True)
