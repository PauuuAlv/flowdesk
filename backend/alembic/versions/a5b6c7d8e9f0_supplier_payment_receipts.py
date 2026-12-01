"""comprobante adjunto en pagos a proveedores

Cada pago puede llevar un comprobante (PDF o imagen). El archivo se guarda en
MEDIA_ROOT/payment_receipts/<tenant>/ y la fila conserva su nombre original,
tipo y tamaño.

Revision ID: a5b6c7d8e9f0
Revises: a4f5a6b7c8d9
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a5b6c7d8e9f0"
down_revision: Union[str, None] = "a4f5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("supplier_payments", sa.Column("receipt_path", sa.String(255), nullable=True))
    op.add_column("supplier_payments", sa.Column("receipt_filename", sa.String(255), nullable=True))
    op.add_column("supplier_payments", sa.Column("receipt_content_type", sa.String(100), nullable=True))
    op.add_column("supplier_payments", sa.Column("receipt_size", sa.Integer(), nullable=True))


def downgrade() -> None:
    for column in ("receipt_size", "receipt_content_type", "receipt_filename", "receipt_path"):
        op.drop_column("supplier_payments", column)
