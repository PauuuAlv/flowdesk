"""add subscription billing lifecycle

Revision ID: c0b1c2d3e4f5
Revises: f9a0b1c2d3e4
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c0b1c2d3e4f5"
down_revision: Union[str, None] = "f9a0b1c2d3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("billing_cycle", sa.String(20), nullable=False, server_default="monthly"))
    op.add_column("tenants", sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tenants", sa.Column("grace_ends_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tenants", sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE tenants SET trial_ends_at = subscription_started_at + interval '14 days' WHERE subscription_status = 'trial'")
    op.create_table(
        "subscription_payments",
        sa.Column("plan_key", sa.String(30), nullable=False),
        sa.Column("billing_cycle", sa.String(20), nullable=False),
        sa.Column("amount_mxn", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False, server_default="simulation"),
        sa.Column("provider_reference", sa.String(120), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_reason", sa.String(255), nullable=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), server_default=sa.text("'00000000-0000-0000-0000-000000000000'::uuid"), nullable=False),
        sa.Column("created_by_type", sa.String(20), server_default="system", nullable=False),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), server_default=sa.text("'00000000-0000-0000-0000-000000000000'::uuid"), nullable=False),
        sa.Column("updated_by_type", sa.String(20), server_default="system", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_reference"),
    )
    op.create_index("ix_subscription_payments_tenant_id", "subscription_payments", ["tenant_id"])
    op.create_index("ix_subscription_payments_status", "subscription_payments", ["status"])


def downgrade() -> None:
    op.drop_index("ix_subscription_payments_status", table_name="subscription_payments")
    op.drop_index("ix_subscription_payments_tenant_id", table_name="subscription_payments")
    op.drop_table("subscription_payments")
    op.drop_column("tenants", "cancel_at_period_end")
    op.drop_column("tenants", "grace_ends_at")
    op.drop_column("tenants", "trial_ends_at")
    op.drop_column("tenants", "billing_cycle")
