"""órdenes de compra a proveedores

- Nueva tabla `purchase_orders` (folio OC-AAAA-0001 por empresa) con copia de
  las condiciones de pago del proveedor y liga opcional a la cotización.
- Nueva tabla `purchase_order_items` con cantidad recibida y liga opcional a la
  partida de la cotización.
- Permisos purchase_orders.*: el Administrador recibe todos; Miembro y Visor
  solo `purchase_orders.view`.

Revision ID: a2d3e4f5c6b7
Revises: a1c2e3f4b5d6
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a2d3e4f5c6b7"
down_revision: Union[str, None] = "a1c2e3f4b5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SYSTEM_ID = sa.text("'00000000-0000-0000-0000-000000000000'::uuid")
SYSTEM_TYPE = sa.text("'system'")
UUID = postgresql.UUID(as_uuid=True)

PERMISSIONS = (
    ("purchase_orders.view", "purchase_orders", "Ver órdenes de compra"),
    ("purchase_orders.create", "purchase_orders", "Crear órdenes de compra"),
    ("purchase_orders.update", "purchase_orders", "Editar órdenes de compra en borrador"),
    ("purchase_orders.status", "purchase_orders", "Enviar o cancelar órdenes de compra"),
    ("purchase_orders.receive", "purchase_orders", "Registrar la recepción de mercancía"),
)


def _base_columns():
    return [
        sa.Column("id", UUID, primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("created_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
        sa.Column("updated_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("updated_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
    ]


def upgrade():
    op.create_table(
        "purchase_orders",
        *_base_columns(),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("prefix", sa.String(12), nullable=False, server_default="OC"),
        sa.Column("supplier_id", UUID, sa.ForeignKey("suppliers.id"), nullable=False),
        sa.Column("quote_id", UUID, sa.ForeignKey("quotes.id"), nullable=True),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("expected_date", sa.Date(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="MXN"),
        sa.Column("payment_terms", sa.String(20), nullable=False, server_default="cash"),
        sa.Column("credit_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("subtotal", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("tax", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("total", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("tenant_id", "sequence", name="uq_purchase_order_tenant_sequence"),
    )
    for column in ("tenant_id", "supplier_id", "quote_id", "owner_user_id", "expected_date", "status"):
        op.create_index(op.f(f"ix_purchase_orders_{column}"), "purchase_orders", [column])

    op.create_table(
        "purchase_order_items",
        *_base_columns(),
        sa.Column(
            "purchase_order_id", UUID, sa.ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("product_id", UUID, sa.ForeignKey("products.id"), nullable=True),
        sa.Column("quote_item_id", UUID, sa.ForeignKey("quote_items.id", ondelete="SET NULL"), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("supplier_sku", sa.String(60), nullable=True),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=False),
        sa.Column("unit_cost", sa.Numeric(14, 2), nullable=False),
        sa.Column("tax_rate", sa.Numeric(5, 2), nullable=False, server_default="16"),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("received_quantity", sa.Numeric(12, 2), nullable=False, server_default="0"),
    )
    for column in ("purchase_order_id", "product_id", "quote_item_id"):
        op.create_index(op.f(f"ix_purchase_order_items_{column}"), "purchase_order_items", [column])

    # ON CONFLICT: la API pudo haberlos insertado ya al arrancar.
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
                 ELSE ARRAY['purchase_orders.view'] END
        ) AS p(code)
        WHERE r.template_key IN ('admin', 'member', 'viewer')
        ON CONFLICT DO NOTHING
        """
    )


def downgrade():
    op.execute("DELETE FROM role_permissions WHERE permission_code LIKE 'purchase_orders.%'")
    op.execute("DELETE FROM permissions WHERE code LIKE 'purchase_orders.%'")
    op.drop_table("purchase_order_items")
    op.drop_table("purchase_orders")
