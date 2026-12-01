"""TEST-TENANT-001 a 004 (plan maestro, sección 6): un usuario de la empresa A
nunca puede leer, editar ni borrar registros de la empresa B, aunque conozca el id.

Necesitan PostgreSQL con las migraciones aplicadas (en CI se levanta un
servicio de base de datos). Si no hay base disponible, se omiten. Todo corre
dentro de una transacción que se revierte al final: no deja datos.
"""
import unittest
import uuid
from datetime import date, timedelta

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import text

from app.schemas.crm_service import CancelRequest, LeadPayload, TicketCommentRequest
from app.schemas.client import UpdateClientRequest

try:
    from app.core.database import SessionLocal, engine

    with engine.connect() as connection:
        connection.execute(text("SELECT 1 FROM leads LIMIT 1"))
    DATABASE_READY = True
except Exception:  # pragma: no cover - sin base de datos
    DATABASE_READY = False


@unittest.skipUnless(DATABASE_READY, "Requiere PostgreSQL con migraciones")
class TenantIsolationTests(unittest.TestCase):
    def setUp(self):
        from app.models.client import Client
        from app.models.crm_service import Contract, Lead, Ticket
        from app.models.role import Role
        from app.models.tenant import Tenant
        from app.models.user import User

        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        self.db = SessionLocal(bind=self.connection, join_transaction_mode="create_savepoint")
        suffix = uuid.uuid4().hex[:8]
        self.users, self.records = {}, {}
        for name in ("a", "b"):
            tenant = Tenant(id=uuid.uuid4(), name=f"Empresa {name} {suffix}", slug=f"iso-{name}-{suffix}")
            self.db.add(tenant)
            self.db.flush()
            role = Role(id=uuid.uuid4(), tenant_id=tenant.id, name="Administrador", description="Prueba",
                        template_key="admin", is_protected=True)
            self.db.add(role)
            self.db.flush()
            user = User(id=uuid.uuid4(), tenant_id=tenant.id, role_id=role.id, email=f"{name}-{suffix}@example.com",
                        full_name=f"Usuario {name}", status="active", hashed_password="x")
            self.db.add(user)
            self.db.flush()
            client = Client(tenant_id=tenant.id, company_name=f"Cliente {name}", contact_name="Contacto",
                            email=f"cliente-{name}-{suffix}@example.com", status="active")
            self.db.add(client)
            self.db.flush()
            lead = Lead(tenant_id=tenant.id, full_name=f"Lead {name}", owner_user_id=user.id, status="open")
            contract = Contract(tenant_id=tenant.id, sequence=1, client_id=client.id, owner_user_id=user.id,
                                title="Contrato", start_date=date.today(), end_date=date.today() + timedelta(days=90))
            self.db.add_all([lead, contract])
            self.db.flush()
            ticket = Ticket(tenant_id=tenant.id, sequence=1, client_id=client.id, title="Ticket",
                            reporter_user_id=user.id, status="open")
            self.db.add(ticket)
            self.db.flush()
            self.users[name] = user
            self.records[name] = {"client": client, "lead": lead, "contract": contract, "ticket": ticket}
        # Los permisos se leen del rol: el administrador de prueba los tiene todos.
        from app.core.permissions import PERMISSION_CODES
        from app.models.role import RolePermission
        for user in self.users.values():
            for code in PERMISSION_CODES:
                self.db.add(RolePermission(role_id=user.role_id, tenant_id=user.tenant_id, permission_code=code))
        self.db.flush()
        for user in self.users.values():
            self.db.refresh(user)

    def tearDown(self):
        self.db.close()
        self.transaction.rollback()
        self.connection.close()

    def assert_hidden(self, call):
        with self.assertRaises(HTTPException) as ctx:
            call()
        self.assertIn(ctx.exception.status_code, (403, 404))

    def test_tenant_001_lists_only_show_own_records(self):
        from app.api.v1 import contracts, leads, tickets
        from app.repositories.client_repository import ClientRepository
        a, b = self.users["a"], self.records["b"]
        self.assertNotIn(b["client"].id, [c.id for c in ClientRepository(self.db).list_filtered(a.tenant_id)])
        self.assertNotIn(str(b["lead"].id), [x.id for x in leads.list_leads(None, None, self.db, a)])
        self.assertNotIn(str(b["contract"].id), [x.id for x in contracts.list_contracts(None, None, None, self.db, a)])
        self.assertNotIn(str(b["ticket"].id), [x.id for x in tickets.list_tickets(None, None, None, False, self.db, a)])

    def test_tenant_002_read_by_id_returns_404(self):
        from app.api.v1 import clients, contracts, leads, tickets
        a, b = self.users["a"], self.records["b"]
        self.assert_hidden(lambda: clients.get_client(b["client"].id, self.db, a))
        self.assert_hidden(lambda: leads.get_lead(b["lead"].id, self.db, a))
        self.assert_hidden(lambda: contracts.get_one(b["contract"].id, self.db, a))
        self.assert_hidden(lambda: tickets.get_ticket(b["ticket"].id, self.db, a))
        self.assert_hidden(lambda: clients.client_history(b["client"].id, self.db, a))

    def test_tenant_003_update_by_id_is_rejected(self):
        from app.api.v1 import clients, contracts, leads, tickets
        a, b = self.users["a"], self.records["b"]
        self.assert_hidden(lambda: leads.update_lead(b["lead"].id, LeadPayload(full_name="Robado"), self.db, a))
        self.assert_hidden(lambda: clients.update_client(
            b["client"].id,
            UpdateClientRequest(company_name="Robado", contact_name="Robado", email="robado@example.com", status="active"),
            self.db, a,
        ))
        self.assert_hidden(lambda: contracts.cancel_contract(b["contract"].id, CancelRequest(reason="intento"), self.db, a))
        self.assert_hidden(lambda: tickets.add_comment(
            b["ticket"].id, TicketCommentRequest(body="intento", status="closed"), BackgroundTasks(), self.db, a
        ))
        self.db.refresh(b["ticket"])
        self.assertEqual(b["ticket"].status, "open")

    def test_tenant_004_cannot_link_foreign_records(self):
        """Crear algo propio que apunte a un registro ajeno también se rechaza."""
        from app.api.v1 import tickets
        from app.schemas.crm_service import TicketPayload
        a, b = self.users["a"], self.records["b"]
        self.assert_hidden(lambda: tickets.create_ticket(
            TicketPayload(client_id=str(b["client"].id), title="Ticket ajeno"), BackgroundTasks(), self.db, a
        ))


if __name__ == "__main__":
    unittest.main()
