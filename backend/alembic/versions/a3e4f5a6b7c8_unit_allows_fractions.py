"""unidades de medida: admite fracciones o solo unidades completas

Agrega measurement_units.allows_fractions. Las unidades existentes quedan como
"solo unidades completas", salvo las que por naturaleza se miden de forma
continua (hora, kilo, litro, metro…), que quedan admitiendo fracciones. Cada
empresa puede cambiarlo después en su catálogo de unidades.

Revision ID: a3e4f5a6b7c8
Revises: a2d3e4f5c6b7
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a3e4f5a6b7c8"
down_revision: Union[str, None] = "a2d3e4f5c6b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Claves y abreviaturas de unidades continuas (comparadas en minúsculas).
CONTINUOUS = (
    "hour", "hora", "horas", "h", "hr", "hrs",
    "kg", "kilo", "kilogramo", "kilogramos", "g", "gr", "gramo", "gramos", "ton", "tonelada",
    "l", "lt", "litro", "litros", "ml", "mililitro",
    "m", "mt", "metro", "metros", "cm", "centimetro", "km", "m2", "m3", "metro-cuadrado", "metro-cubico",
)


def upgrade():
    op.add_column(
        "measurement_units",
        sa.Column("allows_fractions", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    values = ",".join(f"'{x}'" for x in CONTINUOUS)
    op.execute(
        f"""
        UPDATE measurement_units SET allows_fractions = true
        WHERE lower(key) IN ({values}) OR lower(abbreviation) IN ({values})
        """
    )


def downgrade():
    op.drop_column("measurement_units", "allows_fractions")
