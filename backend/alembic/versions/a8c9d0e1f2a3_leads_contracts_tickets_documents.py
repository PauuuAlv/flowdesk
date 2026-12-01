"""leads, contratos, renovaciones, tickets, documentos y sesiones de refresh

Cubre los pendientes del plan maestro:
- EPIC-007 Leads (RF-024 a RF-026).
- EPIC-014/015 Contratos y renovaciones (RF-043 a RF-048).
- EPIC-016 Tickets con comentarios (RF-049 a RF-052).
- EPIC-017 Documentos adjuntos (RF-065 a RF-067).
- RNF-006 / RF-004: refresh tokens con rotación y revocación (logout real).
- RF-015: RFC del cliente para buscarlo.

Revision ID: a8c9d0e1f2a3
Revises: a7b8c9d0e1f2
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a8c9d0e1f2a3"
down_revision: Union[str, None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SYSTEM_ID = sa.text("'00000000-0000-0000-0000-000000000000'::uuid")
SYSTEM_TYPE = sa.text("'system'")
UUID = postgresql.UUID(as_uuid=True)

PERMISSIONS = (
    ("leads.view", "leads", "Ver prospectos (leads)"),
    ("leads.create", "leads", "Registrar prospectos"),
    ("leads.update", "leads", "Editar prospectos y cambiar su estado"),
    ("leads.convert", "leads", "Convertir prospectos en cliente y oportunidad"),
    ("contracts.view", "contracts", "Ver contratos y renovaciones"),
    ("contracts.create", "contracts", "Generar contratos"),
    ("contracts.update", "contracts", "Editar, cancelar y renovar contratos"),
    ("tickets.view", "tickets", "Ver tickets de soporte"),
    ("tickets.create", "tickets", "Crear tickets de soporte"),
    ("tickets.update", "tickets", "Asignar, comentar y cambiar el estado de tickets"),
    ("documents.view", "documents", "Ver y descargar documentos adjuntos"),
    ("documents.upload", "documents", "Subir documentos adjuntos"),
    ("documents.delete", "documents", "Eliminar documentos adjuntos"),
)
MEMBER_CODES = (
    "leads.view", "leads.create", "leads.update", "leads.convert",
    "contracts.view", "tickets.view", "tickets.create", "tickets.update",
    "documents.view", "documents.upload",
)


def _base(tenant=True):
    columns = [
        sa.Column("id", UUID, primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("created_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
        sa.Column("updated_by", UUID, nullable=False, server_default=SYSTEM_ID),
        sa.Column("updated_by_type", sa.String(20), nullable=False, server_default=SYSTEM_TYPE),
    ]
    if tenant:
        columns.append(sa.Column("tenant_id", UUID, nullable=False))
    return columns


def _indexes(table, columns):
    for column in columns:
        op.create_index(op.f(f"ix_{table}_{column}"), table, [column])


def upgrade():
    op.add_column("clients", sa.Column("tax_id", sa.String(20), nullable=True))
    op.create_index(op.f("ix_clients_tax_id"), "clients", ["tax_id"])

    op.create_table(
        "leads", *_base(),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("company_name", sa.String(120), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(30), nullable=True),
        sa.Column("job_title", sa.String(120), nullable=True),
        sa.Column("source", sa.String(20), nullable=False, server_default="other"),
        sa.Column("status", sa.String(20), nullable=False, server_default="new"),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("estimated_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="MXN"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("discard_reason", sa.String(300), nullable=True),
        sa.Column("converted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("converted_client_id", UUID, sa.ForeignKey("clients.id"), nullable=True),
        sa.Column("converted_opportunity_id", UUID, sa.ForeignKey("opportunities.id"), nullable=True),
    )
    _indexes("leads", ("tenant_id", "full_name", "company_name", "email", "status", "owner_user_id"))

    op.create_table(
        "contracts", *_base(),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("prefix", sa.String(12), nullable=False, server_default="CTR"),
        sa.Column("client_id", UUID, sa.ForeignKey("clients.id"), nullable=False),
        sa.Column("quote_id", UUID, sa.ForeignKey("quotes.id"), nullable=True),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="MXN"),
        sa.Column("billing_frequency", sa.String(20), nullable=False, server_default="one_time"),
        sa.Column("renewal_notice_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("auto_renew", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("terms", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("cancel_reason", sa.String(300), nullable=True),
        sa.Column("renewed_from_id", UUID, sa.ForeignKey("contracts.id"), nullable=True),
        sa.UniqueConstraint("tenant_id", "sequence", name="uq_contract_tenant_sequence"),
        sa.CheckConstraint("end_date >= start_date", name="ck_contract_dates"),
    )
    _indexes("contracts", ("tenant_id", "client_id", "quote_id", "owner_user_id", "end_date", "status"))

    op.create_table(
        "renewals", *_base(),
        sa.Column("contract_id", UUID, sa.ForeignKey("contracts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="in_progress"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("outcome_notes", sa.String(300), nullable=True),
        sa.Column("new_contract_id", UUID, sa.ForeignKey("contracts.id"), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    _indexes("renewals", ("tenant_id", "contract_id", "owner_user_id", "status"))

    op.create_table(
        "tickets", *_base(),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("prefix", sa.String(12), nullable=False, server_default="TCK"),
        sa.Column("client_id", UUID, sa.ForeignKey("clients.id"), nullable=False),
        sa.Column("contract_id", UUID, sa.ForeignKey("contracts.id"), nullable=True),
        sa.Column("contact_id", UUID, sa.ForeignKey("contacts.id"), nullable=True),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(20), nullable=False, server_default="support"),
        sa.Column("priority", sa.String(10), nullable=False, server_default="normal"),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("assignee_user_id", UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reporter_user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "sequence", name="uq_ticket_tenant_sequence"),
    )
    _indexes("tickets", ("tenant_id", "client_id", "contract_id", "priority", "status", "assignee_user_id"))

    op.create_table(
        "ticket_comments", *_base(),
        sa.Column("ticket_id", UUID, sa.ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_internal", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("status_change", sa.String(40), nullable=True),
    )
    _indexes("ticket_comments", ("tenant_id", "ticket_id"))

    op.create_table(
        "documents", *_base(),
        sa.Column("entity_type", sa.String(20), nullable=False),
        sa.Column("entity_id", UUID, nullable=False),
        sa.Column("file_path", sa.String(255), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(300), nullable=True),
        sa.Column("uploaded_by_user_id", UUID, sa.ForeignKey("users.id"), nullable=True),
    )
    _indexes("documents", ("tenant_id", "entity_type", "entity_id"))

    op.create_table(
        "refresh_sessions", *_base(tenant=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", UUID, nullable=False),
        sa.Column("family_id", UUID, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by_id", UUID, nullable=True),
        sa.Column("user_agent", sa.String(255), nullable=True),
    )
    _indexes("refresh_sessions", ("user_id", "tenant_id", "family_id"))

    values = ",".join(f"('{c}', '{m}', '{d}')" for c, m, d in PERMISSIONS)
    op.execute(f"INSERT INTO permissions (code, module, description) VALUES {values} ON CONFLICT (code) DO NOTHING")
    all_codes = ",".join(f"'{c}'" for c, _m, _d in PERMISSIONS)
    member = ",".join(f"'{c}'" for c in MEMBER_CODES)
    views = ",".join(f"'{c}'" for c, _m, _d in PERMISSIONS if c.endswith(".view"))
    op.execute(
        f"""
        INSERT INTO role_permissions (role_id, tenant_id, permission_code)
        SELECT r.id, r.tenant_id, p.code
        FROM roles r
        CROSS JOIN LATERAL unnest(
            CASE r.template_key
                WHEN 'admin' THEN ARRAY[{all_codes}]
                WHEN 'member' THEN ARRAY[{member}]
                ELSE ARRAY[{views}]
            END
        ) AS p(code)
        WHERE r.template_key IN ('admin', 'member', 'viewer')
        ON CONFLICT DO NOTHING
        """
    )


def downgrade():
    codes = ",".join(f"'{c}'" for c, _m, _d in PERMISSIONS)
    op.execute(f"DELETE FROM role_permissions WHERE permission_code IN ({codes})")
    op.execute(f"DELETE FROM permissions WHERE code IN ({codes})")
    for table in ("refresh_sessions", "documents", "ticket_comments", "tickets", "renewals", "contracts", "leads"):
        op.drop_table(table)
    op.drop_index(op.f("ix_clients_tax_id"), table_name="clients")
    op.drop_column("clients", "tax_id")
