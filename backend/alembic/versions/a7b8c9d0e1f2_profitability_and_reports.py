"""costos, gastos, utilidad, comisiones y reportes

- `operation_expenses`: gastos de cada operación (cotización aceptada).
- `commission_payments`: comisiones liquidadas a vendedores.
- Empresa: porcentaje de comisión por defecto y su base (utilidad o venta).
  Usuario: porcentaje propio opcional (si no, usa el de la empresa).
- Permisos profitability.view, expenses.manage, commissions.manage y
  reports.view: el Administrador todos; el Visor los de consulta.

Revision ID: a7b8c9d0e1f2
Revises: a6b7c8d9e0f1
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, None] = "a6b7c8d9e0f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SYSTEM_ID = sa.text("'00000000-0000-0000-0000-000000000000'::uuid")
SYSTEM_TYPE = sa.text("'system'")
UUID = postgresql.UUID(as_uuid=True)

PERMISSIONS = (
    ("profitability.view", "profitability", "Ver costos, gastos, utilidad y comisiones de las operaciones"),
    ("expenses.manage", "expenses", "Registrar y eliminar gastos de operación"),
    ("commissions.manage", "commissions", "Configurar porcentajes y liquidar comisiones"),
    ("reports.view", "reports", "Ver y exportar reportes de compras, inventario, utilidad y comisiones"),
)
VIEW_CODES = ("profitability.view", "reports.view")


def _base_columns():
    return [
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("created_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
        sa.Column("updated_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("updated_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
    ]


def upgrade():
    op.add_column("tenants", sa.Column("commission_rate", sa.Numeric(5, 2), nullable=False, server_default="10"))
    op.add_column("tenants", sa.Column("commission_basis", sa.String(10), nullable=False, server_default="profit"))
    op.add_column("users", sa.Column("commission_rate", sa.Numeric(5, 2), nullable=True))

    op.create_table(
        "operation_expenses",
        *_base_columns(),
        sa.Column("quote_id", UUID, sa.ForeignKey("quotes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expense_date", sa.Date(), nullable=False),
        sa.Column("category", sa.String(20), nullable=False, server_default="other"),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="MXN"),
        sa.Column("reference", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.CheckConstraint("amount > 0", name="ck_operation_expense_amount_positive"),
    )
    for column in ("tenant_id", "quote_id", "expense_date"):
        op.create_index(op.f(f"ix_operation_expenses_{column}"), "operation_expenses", [column])

    op.create_table(
        "commission_payments",
        *_base_columns(),
        sa.Column("quote_id", UUID, sa.ForeignKey("quotes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("basis", sa.String(10), nullable=False),
        sa.Column("base_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="MXN"),
        sa.Column("paid_date", sa.Date(), nullable=False),
        sa.Column("reference", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="applied"),
        sa.Column("void_reason", sa.String(300), nullable=True),
        sa.CheckConstraint("amount > 0", name="ck_commission_payment_amount_positive"),
    )
    for column in ("tenant_id", "quote_id", "user_id", "paid_date", "status"):
        op.create_index(op.f(f"ix_commission_payments_{column}"), "commission_payments", [column])

    values = ",".join(f"('{c}', '{m}', '{d}')" for c, m, d in PERMISSIONS)
    op.execute(f"INSERT INTO permissions (code, module, description) VALUES {values} ON CONFLICT (code) DO NOTHING")
    all_codes = ",".join(f"'{code}'" for code, _m, _d in PERMISSIONS)
    view_codes = ",".join(f"'{code}'" for code in VIEW_CODES)
    op.execute(
        f"""
        INSERT INTO role_permissions (role_id, tenant_id, permission_code)
        SELECT r.id, r.tenant_id, p.code
        FROM roles r
        CROSS JOIN LATERAL unnest(
            CASE WHEN r.template_key = 'admin' THEN ARRAY[{all_codes}]
                 ELSE ARRAY[{view_codes}] END
        ) AS p(code)
        WHERE r.template_key IN ('admin', 'viewer')
        ON CONFLICT DO NOTHING
        """
    )


def downgrade():
    codes = ",".join(f"'{code}'" for code, _m, _d in PERMISSIONS)
    op.execute(f"DELETE FROM role_permissions WHERE permission_code IN ({codes})")
    op.execute(f"DELETE FROM permissions WHERE code IN ({codes})")
    op.drop_table("commission_payments")
    op.drop_table("operation_expenses")
    op.drop_column("users", "commission_rate")
    op.drop_column("tenants", "commission_basis")
    op.drop_column("tenants", "commission_rate")
