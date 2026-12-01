"""inventario y entregas a clientes

- Productos: existencias, existencia mínima y costo promedio.
- `inventory_movements`: entradas, salidas y ajustes (kárdex). Las
  recepciones de órdenes de compra ya registradas se convierten en entradas,
  así las existencias iniciales coinciden con lo recibido.
- `deliveries`, `delivery_items`, `delivery_evidences`: entregas de
  cotizaciones aceptadas con sus evidencias.
- Permisos inventory.* y deliveries.*: el Administrador todos; el Visor los de
  consulta; el Miembro puede consultar inventario y entregas.

Revision ID: a6b7c8d9e0f1
Revises: a5b6c7d8e9f0
"""
import uuid
from datetime import date
from decimal import Decimal
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a6b7c8d9e0f1"
down_revision: Union[str, None] = "a5b6c7d8e9f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SYSTEM_ID = sa.text("'00000000-0000-0000-0000-000000000000'::uuid")
SYSTEM_TYPE = sa.text("'system'")
UUID = postgresql.UUID(as_uuid=True)

PERMISSIONS = (
    ("inventory.view", "inventory", "Ver existencias y movimientos de inventario"),
    ("inventory.adjust", "inventory", "Registrar entradas, salidas y ajustes de inventario"),
    ("deliveries.view", "deliveries", "Ver entregas a clientes y sus evidencias"),
    ("deliveries.create", "deliveries", "Programar entregas de cotizaciones aceptadas"),
    ("deliveries.update", "deliveries", "Actualizar entregas, subir evidencias y marcarlas como entregadas"),
)
VIEW_CODES = ("inventory.view", "deliveries.view")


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


def _indexes(table, columns):
    for column in columns:
        op.create_index(op.f(f"ix_{table}_{column}"), table, [column])


def upgrade():
    op.add_column("products", sa.Column("stock_quantity", sa.Numeric(14, 2), nullable=False, server_default="0"))
    op.add_column("products", sa.Column("min_stock", sa.Numeric(14, 2), nullable=False, server_default="0"))
    op.add_column("products", sa.Column("average_cost", sa.Numeric(14, 2), nullable=True))
    op.add_column("products", sa.Column("cost_currency", sa.String(3), nullable=True))

    op.create_table(
        "deliveries",
        *_base_columns(),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("prefix", sa.String(12), nullable=False, server_default="ENT"),
        sa.Column("quote_id", UUID, sa.ForeignKey("quotes.id"), nullable=False),
        sa.Column("client_id", UUID, sa.ForeignKey("clients.id"), nullable=False),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("scheduled_date", sa.Date(), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("contact_name", sa.String(140), nullable=True),
        sa.Column("contact_phone", sa.String(40), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="scheduled"),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_by", sa.String(140), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("cancel_reason", sa.String(300), nullable=True),
        sa.UniqueConstraint("tenant_id", "sequence", name="uq_delivery_tenant_sequence"),
    )
    _indexes("deliveries", ("tenant_id", "quote_id", "client_id", "owner_user_id", "scheduled_date", "status"))

    op.create_table(
        "delivery_items",
        *_base_columns(),
        sa.Column("delivery_id", UUID, sa.ForeignKey("deliveries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("quote_item_id", UUID, sa.ForeignKey("quote_items.id"), nullable=False),
        sa.Column("product_id", UUID, sa.ForeignKey("products.id"), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_delivery_item_quantity_positive"),
    )
    _indexes("delivery_items", ("delivery_id", "quote_item_id", "product_id"))

    op.create_table(
        "delivery_evidences",
        *_base_columns(),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("delivery_id", UUID, sa.ForeignKey("deliveries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="photo"),
        sa.Column("file_path", sa.String(255), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("notes", sa.String(300), nullable=True),
    )
    _indexes("delivery_evidences", ("tenant_id", "delivery_id"))

    op.create_table(
        "inventory_movements",
        *_base_columns(),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("product_id", UUID, sa.ForeignKey("products.id"), nullable=False),
        sa.Column("movement_type", sa.String(20), nullable=False),
        sa.Column("source", sa.String(30), nullable=False),
        sa.Column("quantity", sa.Numeric(14, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(14, 2), nullable=False),
        sa.Column("unit_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("movement_date", sa.Date(), nullable=False),
        sa.Column("purchase_order_id", UUID, sa.ForeignKey("purchase_orders.id"), nullable=True),
        sa.Column("delivery_id", UUID, sa.ForeignKey("deliveries.id"), nullable=True),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reference", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
    )
    _indexes(
        "inventory_movements",
        ("tenant_id", "product_id", "movement_type", "source", "movement_date", "purchase_order_id", "delivery_id"),
    )

    _backfill_receipts()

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
        WHERE r.template_key IN ('admin', 'viewer', 'member')
        ON CONFLICT DO NOTHING
        """
    )


def _backfill_receipts():
    """Las recepciones ya capturadas se vuelven entradas de inventario."""
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            """
            SELECT po.tenant_id, poi.product_id, poi.received_quantity, poi.unit_cost, po.currency,
                   po.id AS order_id, po.prefix, po.sequence, po.issue_date,
                   COALESCE(po.expected_date, po.issue_date) AS received_on
            FROM purchase_order_items poi
            JOIN purchase_orders po ON po.id = poi.purchase_order_id
            JOIN products p ON p.id = poi.product_id
            WHERE po.status IN ('partial', 'received')
              AND poi.received_quantity > 0
              AND p.item_type = 'product'
            ORDER BY received_on, po.sequence, poi.position
            """
        )
    ).mappings().all()
    today = date.today()
    state: dict = {}
    movements = []
    for row in rows:
        product = state.setdefault(row["product_id"], {"qty": Decimal("0"), "cost": None, "currency": None})
        qty = Decimal(row["received_quantity"])
        cost = Decimal(row["unit_cost"])
        if product["currency"] in (None, row["currency"]):
            old_value = (product["cost"] or Decimal("0")) * product["qty"]
            product["cost"] = ((old_value + cost * qty) / (product["qty"] + qty)).quantize(Decimal("0.01"))
            product["currency"] = row["currency"]
        product["qty"] += qty
        movements.append(
            {
                "id": uuid.uuid4(),
                "tenant_id": row["tenant_id"],
                "product_id": row["product_id"],
                "movement_type": "in",
                "source": "purchase_receipt",
                "quantity": qty,
                "balance_after": product["qty"],
                "unit_cost": cost,
                "currency": row["currency"],
                "movement_date": min(row["received_on"], today),
                "purchase_order_id": row["order_id"],
                "reference": f"{row['prefix'] or 'OC'}-{row['issue_date'].year}-{row['sequence']:04d}",
                "notes": "Existencia inicial: recepción registrada antes del módulo de inventario.",
            }
        )
    if movements:
        table = sa.table(
            "inventory_movements",
            *(sa.column(name) for name in movements[0]),
        )
        op.bulk_insert(table, movements)
    for product_id, product in state.items():
        conn.execute(
            sa.text(
                "UPDATE products SET stock_quantity = :qty, average_cost = :cost, cost_currency = :currency "
                "WHERE id = :id"
            ),
            {"qty": product["qty"], "cost": product["cost"], "currency": product["currency"], "id": product_id},
        )


def downgrade():
    op.execute(
        "DELETE FROM role_permissions WHERE permission_code LIKE 'inventory.%' OR permission_code LIKE 'deliveries.%'"
    )
    op.execute("DELETE FROM permissions WHERE code LIKE 'inventory.%' OR code LIKE 'deliveries.%'")
    op.drop_table("inventory_movements")
    op.drop_table("delivery_evidences")
    op.drop_table("delivery_items")
    op.drop_table("deliveries")
    for column in ("cost_currency", "average_cost", "min_stock", "stock_quantity"):
        op.drop_column("products", column)
