"""revisión de utilidad: costos capturados a mano y confirmación por operación

- `quote_items.cost_override`: costo unitario capturado al revisar la utilidad de
  una partida que no tiene costo (concepto manual, producto sin costo ni oferta).
- `quotes.profit_confirmed_at/by`: alguien confirmó que la utilidad de la
  operación es la correcta aunque tenga partidas sin costo.
- `tenants.missing_cost_policy`: qué hacer en reportes con operaciones que tienen
  partidas sin costo y nadie ha confirmado: `warn` (se suman con advertencia) o
  `exclude` (no se suman a la utilidad hasta revisarlas).

Revision ID: d7e8f9a0b1c2
Revises: b1c2d3e4f5a6
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d7e8f9a0b1c2"
down_revision: Union[str, None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.add_column("quote_items", sa.Column("cost_override", sa.Numeric(14, 4), nullable=True))
    op.add_column("quotes", sa.Column("profit_confirmed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("quotes", sa.Column(
        "profit_confirmed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True))
    op.add_column("tenants", sa.Column(
        "missing_cost_policy", sa.String(10), nullable=False, server_default="warn"))


def downgrade():
    op.drop_column("tenants", "missing_cost_policy")
    op.drop_column("quotes", "profit_confirmed_by")
    op.drop_column("quotes", "profit_confirmed_at")
    op.drop_column("quote_items", "cost_override")
