"""cuentas por cobrar: cobros de clientes y condiciones de pago del cliente

- `client_payments`: cobros aplicados a cotizaciones aceptadas, con referencia
  bancaria, comprobante y anulación.
- Clientes: condiciones de pago (contado, crédito o anticipo) y días de crédito
  para calcular el vencimiento de lo que deben.
- Permisos collections.*: el Administrador todos; Visor y Miembro consultan.

Revision ID: a9d0e1f2a3b4
Revises: a8c9d0e1f2a3
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a9d0e1f2a3b4"
down_revision: Union[str, None] = "a8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SYSTEM_ID = sa.text("'00000000-0000-0000-0000-000000000000'::uuid")
SYSTEM_TYPE = sa.text("'system'")
UUID = postgresql.UUID(as_uuid=True)

PERMISSIONS = (
    ("collections.view", "collections", "Ver cobros de clientes y cuentas por cobrar"),
    ("collections.create", "collections", "Registrar cobros de clientes"),
    ("collections.void", "collections", "Anular cobros de clientes"),
)


def upgrade():
    op.add_column("clients", sa.Column("payment_terms", sa.String(20), nullable=False, server_default="cash"))
    op.add_column("clients", sa.Column("credit_days", sa.Integer(), nullable=False, server_default="0"))

    op.create_table(
        "client_payments",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("created_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
        sa.Column("updated_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("updated_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
        sa.Column("quote_id", UUID, sa.ForeignKey("quotes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_id", UUID, sa.ForeignKey("clients.id"), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="MXN"),
        sa.Column("method", sa.String(20), nullable=False, server_default="transfer"),
        sa.Column("reference", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="applied"),
        sa.Column("void_reason", sa.String(300), nullable=True),
        sa.Column("receipt_path", sa.String(255), nullable=True),
        sa.Column("receipt_filename", sa.String(255), nullable=True),
        sa.Column("receipt_content_type", sa.String(120), nullable=True),
        sa.Column("receipt_size", sa.Integer(), nullable=True),
        sa.CheckConstraint("amount > 0", name="ck_client_payment_amount_positive"),
    )
    for column in ("tenant_id", "quote_id", "client_id", "payment_date", "status"):
        op.create_index(op.f(f"ix_client_payments_{column}"), "client_payments", [column])

    values = ",".join(f"('{c}', '{m}', '{d}')" for c, m, d in PERMISSIONS)
    op.execute(f"INSERT INTO permissions (code, module, description) VALUES {values} ON CONFLICT (code) DO NOTHING")
    all_codes = ",".join(f"'{c}'" for c, _m, _d in PERMISSIONS)
    op.execute(
        f"""
        INSERT INTO role_permissions (role_id, tenant_id, permission_code)
        SELECT r.id, r.tenant_id, p.code
        FROM roles r
        CROSS JOIN LATERAL unnest(
            CASE WHEN r.template_key = 'admin' THEN ARRAY[{all_codes}]
                 ELSE ARRAY['collections.view'] END
        ) AS p(code)
        WHERE r.template_key IN ('admin', 'member', 'viewer')
        ON CONFLICT DO NOTHING
        """
    )


def downgrade():
    codes = ",".join(f"'{c}'" for c, _m, _d in PERMISSIONS)
    op.execute(f"DELETE FROM role_permissions WHERE permission_code IN ({codes})")
    op.execute(f"DELETE FROM permissions WHERE code IN ({codes})")
    op.drop_table("client_payments")
    op.drop_column("clients", "credit_days")
    op.drop_column("clients", "payment_terms")
