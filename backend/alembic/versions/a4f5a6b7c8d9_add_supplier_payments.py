"""pagos a proveedores

- Nueva tabla `supplier_payments`: pagos aplicados a órdenes de compra, con
  método, referencia bancaria y anulación (no se borran).
- Permisos payments.*: el Administrador recibe todos; el Visor solo
  `payments.view` (como el resto de permisos de consulta). El Miembro no los
  recibe por ser información financiera; se pueden asignar desde Roles.

Revision ID: a4f5a6b7c8d9
Revises: a3e4f5a6b7c8
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a4f5a6b7c8d9"
down_revision: Union[str, None] = "a3e4f5a6b7c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SYSTEM_ID = sa.text("'00000000-0000-0000-0000-000000000000'::uuid")
SYSTEM_TYPE = sa.text("'system'")
UUID = postgresql.UUID(as_uuid=True)

PERMISSIONS = (
    ("payments.view", "payments", "Ver pagos a proveedores y cuentas por pagar"),
    ("payments.create", "payments", "Registrar pagos a proveedores"),
    ("payments.void", "payments", "Anular pagos a proveedores"),
)


def upgrade():
    op.create_table(
        "supplier_payments",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("created_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
        sa.Column("updated_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("updated_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
        sa.Column(
            "purchase_order_id", UUID, sa.ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("supplier_id", UUID, sa.ForeignKey("suppliers.id"), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="MXN"),
        sa.Column("method", sa.String(20), nullable=False, server_default="transfer"),
        sa.Column("reference", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="applied"),
        sa.Column("void_reason", sa.String(300), nullable=True),
        sa.CheckConstraint("amount > 0", name="ck_supplier_payment_amount_positive"),
    )
    for column in ("tenant_id", "purchase_order_id", "supplier_id", "payment_date", "status"):
        op.create_index(op.f(f"ix_supplier_payments_{column}"), "supplier_payments", [column])

    values = ",".join(f"('{c}', '{m}', '{d}')" for c, m, d in PERMISSIONS)
    op.execute(
        f"INSERT INTO permissions (code, module, description) VALUES {values} ON CONFLICT (code) DO NOTHING"
    )
    all_codes = ",".join(f"'{code}'" for code, _m, _d in PERMISSIONS)
    op.execute(
        f"""
        INSERT INTO role_permissions (role_id, tenant_id, permission_code)
        SELECT r.id, r.tenant_id, p.code
        FROM roles r
        CROSS JOIN LATERAL unnest(
            CASE WHEN r.template_key = 'admin' THEN ARRAY[{all_codes}]
                 ELSE ARRAY['payments.view'] END
        ) AS p(code)
        WHERE r.template_key IN ('admin', 'viewer')
        ON CONFLICT DO NOTHING
        """
    )


def downgrade():
    op.execute("DELETE FROM role_permissions WHERE permission_code LIKE 'payments.%'")
    op.execute("DELETE FROM permissions WHERE code LIKE 'payments.%'")
    op.drop_table("supplier_payments")
