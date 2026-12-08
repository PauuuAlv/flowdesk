"""persist saas plan configurations

Revision ID: d1e2f3a4b5c6
Revises: c0b1c2d3e4f5
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d1e2f3a4b5c6"
down_revision: Union[str, None] = "c0b1c2d3e4f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    table = op.create_table(
        "saas_plan_configurations",
        sa.Column("key", sa.String(30), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("monthly_price_mxn", sa.Integer(), nullable=False),
        sa.Column("annual_price_mxn", sa.Integer(), nullable=False),
        sa.Column("included_users", sa.Integer(), nullable=False),
        sa.Column("max_users", sa.Integer(), nullable=False),
        sa.Column("max_clients", sa.Integer(), nullable=False),
        sa.Column("max_products", sa.Integer(), nullable=False),
        sa.Column("features", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.bulk_insert(table, [
        {"key": "basic", "name": "Básico", "monthly_price_mxn": 89900, "annual_price_mxn": 899000,
         "included_users": 5, "max_users": 5, "max_clients": 100, "max_products": 100,
         "features": ["CRM comercial", "Cotizaciones", "Catálogo de productos", "Roles y permisos"], "is_active": True},
        {"key": "professional", "name": "Profesional", "monthly_price_mxn": 249900, "annual_price_mxn": 2499000,
         "included_users": 20, "max_users": 20, "max_clients": 1000, "max_products": 1000,
         "features": ["Todo lo del plan Básico", "Mayor capacidad", "Roles personalizados", "Soporte prioritario"], "is_active": True},
        {"key": "enterprise", "name": "Empresarial", "monthly_price_mxn": 799900, "annual_price_mxn": 7999000,
         "included_users": 50, "max_users": 500, "max_clients": 50000, "max_products": 50000,
         "features": ["Todo lo del plan Profesional", "Capacidad empresarial", "Administración avanzada", "Atención especializada"], "is_active": True},
    ])


def downgrade() -> None:
    op.drop_table("saas_plan_configurations")
