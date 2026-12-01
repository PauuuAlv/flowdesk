from sqlalchemy import Boolean, Column, Index, Integer, String, UniqueConstraint, text

from app.models.base import BaseModel, TenantMixin


class Pipeline(BaseModel, TenantMixin):
    """Embudo de una empresa (RF-021/022). Cada uno tiene sus propias etapas
    (opportunity_stages.pipeline_id).

    - kind="sales": pipelines de oportunidades; toda empresa tiene exactamente un
      predeterminado ("Ventas").
    - kind="leads": el pipeline de prospectos ("Prospectos"), uno por empresa y
      creado de cajón. Sus etapas cerradas son "Convertido en cliente" (won) y
      "Descartado" (lost)."""

    __tablename__ = "pipelines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_pipeline_tenant_name"),
        Index(
            "uq_pipeline_tenant_default", "tenant_id", unique=True,
            postgresql_where=text("is_default"),
        ),
        Index(
            "uq_pipeline_tenant_leads", "tenant_id", unique=True,
            postgresql_where=text("kind = 'leads'"),
        ),
    )

    name = Column(String(80), nullable=False)
    description = Column(String(200), nullable=True)
    position = Column(Integer, nullable=False, default=1)
    is_default = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    # Color (#rrggbb) con el que se distinguen sus actividades en el calendario.
    color = Column(String(7), nullable=False, default="#3b82f6", server_default="#3b82f6")
    # sales (oportunidades) | leads (seguimiento de prospectos)
    kind = Column(String(10), nullable=False, default="sales", server_default="sales", index=True)
