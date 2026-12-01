"""cotización basada en otra (nueva versión de una rechazada o vencida)

Revision ID: f9a0b1c2d3e4
Revises: e8f9a0b1c2d3
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "f9a0b1c2d3e4"
down_revision: Union[str, None] = "e8f9a0b1c2d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.add_column("quotes", sa.Column("source_quote_id", postgresql.UUID(as_uuid=True),
                                      sa.ForeignKey("quotes.id", ondelete="SET NULL"), nullable=True))
    op.create_index(op.f("ix_quotes_source_quote_id"), "quotes", ["source_quote_id"])


def downgrade():
    op.drop_index(op.f("ix_quotes_source_quote_id"), table_name="quotes")
    op.drop_column("quotes", "source_quote_id")
