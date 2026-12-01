"""proveedores y precios de compra por producto

- Nueva tabla `suppliers`: datos del proveedor y condiciones comerciales de
  compra (pago, días de crédito, tiempo de entrega, moneda).
- Nueva tabla `supplier_products`: costo de compra de cada producto del
  catálogo con cada proveedor.
- Permisos suppliers.*: el Administrador recibe todos; Miembro y Visor solo
  `suppliers.view`.

Revision ID: a1c2e3f4b5d6
Revises: a0b1c2d3e4f5
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a1c2e3f4b5d6"
down_revision: Union[str, None] = "a0b1c2d3e4f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SYSTEM_ID = sa.text("'00000000-0000-0000-0000-000000000000'::uuid")
SYSTEM_TYPE = sa.text("'system'")

PERMISSIONS = (
    ("suppliers.view", "suppliers", "Ver proveedores"),
    ("suppliers.create", "suppliers", "Crear proveedores"),
    ("suppliers.update", "suppliers", "Editar proveedores y sus precios de compra"),
    ("suppliers.delete", "suppliers", "Activar o desactivar proveedores"),
)


def _base_columns():
    uuid = postgresql.UUID(as_uuid=True)
    return [
        sa.Column("id", uuid, primary_key=True),
        sa.Column("tenant_id", uuid, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", uuid, nullable=False, server_default=SYSTEM_ID),
        sa.Column("created_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
        sa.Column("updated_by", uuid, nullable=False, server_default=SYSTEM_ID),
        sa.Column("updated_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
    ]


def upgrade():
    op.create_table(
        "suppliers",
        *_base_columns(),
        sa.Column("company_name", sa.String(120), nullable=False),
        sa.Column("tax_id", sa.String(20), nullable=True),
        sa.Column("contact_name", sa.String(120), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(30), nullable=True),
        sa.Column("website", sa.String(255), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("payment_terms", sa.String(20), nullable=False, server_default="cash"),
        sa.Column("credit_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lead_time_days", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="MXN"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("tenant_id", "tax_id", name="uq_supplier_tenant_tax_id"),
    )
    for column in ("tenant_id", "company_name", "tax_id", "email", "status"):
        op.create_index(op.f(f"ix_suppliers_{column}"), "suppliers", [column])

    op.create_table(
        "supplier_products",
        *_base_columns(),
        sa.Column(
            "supplier_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("suppliers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("supplier_sku", sa.String(60), nullable=True),
        sa.Column("cost", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="MXN"),
        sa.Column("lead_time_days", sa.Integer(), nullable=True),
        sa.Column("min_order_quantity", sa.Numeric(14, 2), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("supplier_id", "product_id", name="uq_supplier_product"),
    )
    for column in ("tenant_id", "supplier_id", "product_id"):
        op.create_index(op.f(f"ix_supplier_products_{column}"), "supplier_products", [column])

    # ON CONFLICT: la API pudo haberlos insertado ya al arrancar
    # (sync_permission_catalog) si se reinició antes de migrar.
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
                 ELSE ARRAY['suppliers.view'] END
        ) AS p(code)
        WHERE r.template_key IN ('admin', 'member', 'viewer')
        ON CONFLICT DO NOTHING
        """
    )


def downgrade():
    op.execute("DELETE FROM role_permissions WHERE permission_code LIKE 'suppliers.%'")
    op.execute("DELETE FROM permissions WHERE code LIKE 'suppliers.%'")
    op.drop_table("supplier_products")
    op.drop_table("suppliers")
