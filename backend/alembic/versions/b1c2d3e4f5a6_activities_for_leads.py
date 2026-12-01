"""actividades de prospectos y permiso para ver las actividades del equipo

- `activities.lead_id`: una actividad puede pertenecer a un prospecto (pipeline
  de prospectos). `client_id` deja de ser obligatorio, pero siempre debe haber
  cliente o prospecto. Al convertir el prospecto, sus actividades pasan al cliente.
- `activities.view` ahora significa "ver las actividades de todo el equipo":
  las propias se ven siempre, sin permiso.

Revision ID: b1c2d3e4f5a6
Revises: a9d0e1f2a3b4
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, None] = "a9d0e1f2a3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.add_column("activities", sa.Column(
        "lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=True))
    op.create_index(op.f("ix_activities_lead_id"), "activities", ["lead_id"])
    op.alter_column("activities", "client_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.create_check_constraint("ck_activity_client_or_lead", "activities", "client_id IS NOT NULL OR lead_id IS NOT NULL")
    op.execute("UPDATE permissions SET description = 'Ver las actividades de todo el equipo' WHERE code = 'activities.view'")


def downgrade():
    op.execute("UPDATE permissions SET description = 'Ver actividades' WHERE code = 'activities.view'")
    op.execute("DELETE FROM activities WHERE client_id IS NULL")
    op.drop_constraint("ck_activity_client_or_lead", "activities", type_="check")
    op.alter_column("activities", "client_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
    op.drop_index(op.f("ix_activities_lead_id"), table_name="activities")
    op.drop_column("activities", "lead_id")
