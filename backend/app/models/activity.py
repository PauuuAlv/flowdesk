from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.models.base import BaseModel, TenantMixin


class Activity(BaseModel, TenantMixin):
    __tablename__ = "activities"
    __table_args__ = (
        CheckConstraint("client_id IS NOT NULL OR lead_id IS NOT NULL", name="ck_activity_client_or_lead"),
    )

    # Una actividad es de un cliente o de un prospecto (pipeline de prospectos).
    # Al convertir el prospecto, sus actividades pasan al cliente nuevo.
    client_id = Column(UUID(as_uuid=True), ForeignKey("clients.id"), nullable=True, index=True)
    lead_id = Column(UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"), nullable=True, index=True)
    opportunity_id = Column(UUID(as_uuid=True), ForeignKey("opportunities.id"), nullable=True, index=True)
    owner_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    activity_type = Column(String(20), nullable=False, index=True)
    title = Column(String(140), nullable=False)
    description = Column(Text, nullable=True)
    scheduled_at = Column(DateTime(timezone=True), nullable=False, index=True)
    status = Column(String(20), nullable=False, default="pending", index=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    client = relationship("Client", lazy="joined")
    lead = relationship("Lead", lazy="joined")
    opportunity = relationship("Opportunity", lazy="joined")
    owner = relationship("User", lazy="joined")
    reminders = relationship("ActivityReminder", lazy="selectin", cascade="all, delete-orphan",
        order_by="ActivityReminder.remind_at", passive_deletes=True)

    @property
    def subject_name(self) -> str:
        """Cliente (o prospecto) al que pertenece la actividad, para mostrarlo."""
        if self.client is not None:
            return self.client.company_name
        if self.lead is not None:
            return self.lead.company_name or self.lead.full_name
        return ""
