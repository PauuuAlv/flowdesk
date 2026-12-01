"""pipeline de prospectos de cajón para todas las empresas

- `pipelines.kind`: sales (oportunidades) | leads (seguimiento de prospectos).
  Una empresa tiene a lo más un pipeline de prospectos.
- `leads.stage_id`: etapa del prospecto en ese pipeline. `leads.status` queda
  derivado del tipo de etapa: open | converted | discarded.
- A cada empresa existente se le crea el pipeline "Prospectos" con sus etapas
  (Nuevo, Contactado, Calificado, Convertido en cliente, Descartado) y cada
  prospecto se ubica en la etapa equivalente a su estado anterior.

Revision ID: e8f9a0b1c2d3
Revises: d7e8f9a0b1c2
"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "e8f9a0b1c2d3"
down_revision: Union[str, None] = "d7e8f9a0b1c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (clave, nombre, posición, tipo, probabilidad, color, estados anteriores que caen aquí)
STAGES = (
    ("lead-new", "Nuevo", 1, "normal", 10, "#3b82f6", ("new",)),
    ("lead-contacted", "Contactado", 2, "normal", 30, "#06b6d4", ("contacted",)),
    ("lead-qualified", "Calificado", 3, "normal", 60, "#8b5cf6", ("qualified",)),
    ("lead-converted", "Convertido en cliente", 4, "won", 100, "#22c55e", ("converted",)),
    ("lead-discarded", "Descartado", 5, "lost", 0, "#ef4444", ("discarded",)),
)
NEW_STATUS = {"normal": "open", "won": "converted", "lost": "discarded"}


def upgrade():
    op.add_column("pipelines", sa.Column("kind", sa.String(10), nullable=False, server_default="sales"))
    op.create_index(op.f("ix_pipelines_kind"), "pipelines", ["kind"])
    op.create_index(
        "uq_pipeline_tenant_leads", "pipelines", ["tenant_id"], unique=True,
        postgresql_where=sa.text("kind = 'leads'"),
    )
    op.add_column("leads", sa.Column(
        "stage_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("opportunity_stages.id"), nullable=True))
    op.create_index(op.f("ix_leads_stage_id"), "leads", ["stage_id"])

    bind = op.get_bind()
    for (tenant_id,) in bind.execute(sa.text("SELECT id FROM tenants")).fetchall():
        names = {n for (n,) in bind.execute(sa.text("SELECT name FROM pipelines WHERE tenant_id = :t"), {"t": tenant_id})}
        name = "Prospectos" if "Prospectos" not in names else "Prospectos (seguimiento)"
        position = (bind.execute(sa.text("SELECT COUNT(*) FROM pipelines WHERE tenant_id = :t"), {"t": tenant_id}).scalar() or 0) + 1
        pipeline_id = uuid.uuid4()
        bind.execute(sa.text(
            "INSERT INTO pipelines (id, tenant_id, name, description, position, is_default, is_active, color, kind, created_at, updated_at) "
            "VALUES (:id, :t, :name, :description, :position, false, true, '#14b8a6', 'leads', now(), now())"
        ), {"id": pipeline_id, "t": tenant_id, "name": name, "position": position,
            "description": "Seguimiento de prospectos hasta convertirlos en clientes"})
        taken = {k for (k,) in bind.execute(sa.text("SELECT key FROM opportunity_stages WHERE tenant_id = :t"), {"t": tenant_id})}
        for base, stage_name, stage_position, stage_type, probability, color, old_statuses in STAGES:
            key, n = base, 2
            while key in taken:
                key, n = f"{base}-{n}", n + 1
            taken.add(key)
            stage_id = uuid.uuid4()
            bind.execute(sa.text(
                "INSERT INTO opportunity_stages (id, tenant_id, pipeline_id, key, name, position, stage_type, "
                "default_probability, color, is_active, created_at, updated_at) "
                "VALUES (:id, :t, :p, :key, :name, :position, :type, :probability, :color, true, now(), now())"
            ), {"id": stage_id, "t": tenant_id, "p": pipeline_id, "key": key, "name": stage_name,
                "position": stage_position, "type": stage_type, "probability": probability, "color": color})
            bind.execute(sa.text(
                "UPDATE leads SET stage_id = :s, status = :status WHERE tenant_id = :t AND status = ANY(:old)"
            ), {"s": stage_id, "status": NEW_STATUS[stage_type], "t": tenant_id, "old": list(old_statuses)})
    op.alter_column("leads", "status", server_default="open")


def downgrade():
    op.alter_column("leads", "status", server_default="new")
    op.execute(
        "UPDATE leads SET status = CASE s.key "
        "WHEN 'lead-contacted' THEN 'contacted' WHEN 'lead-qualified' THEN 'qualified' ELSE 'new' END "
        "FROM opportunity_stages s WHERE s.id = leads.stage_id AND leads.status = 'open'"
    )
    op.execute("UPDATE leads SET status = 'new' WHERE status = 'open'")
    op.drop_index(op.f("ix_leads_stage_id"), table_name="leads")
    op.drop_column("leads", "stage_id")
    op.execute(
        "DELETE FROM opportunity_stages WHERE pipeline_id IN (SELECT id FROM pipelines WHERE kind = 'leads')"
    )
    op.execute("DELETE FROM pipelines WHERE kind = 'leads'")
    op.drop_index("uq_pipeline_tenant_leads", table_name="pipelines")
    op.drop_index(op.f("ix_pipelines_kind"), table_name="pipelines")
    op.drop_column("pipelines", "kind")
