"""Llena una empresa existente con datos de prueba realistas.

Uso (dentro del contenedor backend):
    python -m app.scripts.seed_demo_data            # empresa 'lenovo'
    python -m app.scripts.seed_demo_data <slug>     # otra empresa
    python -m app.scripts.seed_demo_data <slug> --pagos
        # solo agrega pagos de prueba a las órdenes demo que aún no tienen
    python -m app.scripts.seed_demo_data <slug> --operaciones
        # solo agrega inventario, entregas, gastos y una comisión de prueba
    python -m app.scripts.seed_demo_data <slug> --cobros
        # solo agrega inventario, entregas, gastos y una comisión de prueba

Crea: vendedores, marcas, categorías, productos y servicios, clientes con
contactos, proveedores con su lista de precios, oportunidades en todas las
etapas (con historial), actividades (pasadas y próximas), cotizaciones en
todos los estados, órdenes de compra, pagos a proveedores, inventario,
entregas, gastos de operación y una comisión liquidada.

Es idempotente: si la empresa ya tiene el cliente marcador
(compras@demo-abarrotes-lupita.mx) no hace nada.

Usuarios de prueba creados (solo para desarrollo local):
    ana.lopez@flowdesk-demo.mx      / Demo1234!   (Miembro)
    carlos.mendez@flowdesk-demo.mx  / Demo1234!   (Miembro)
    sofia.ruiz@flowdesk-demo.mx     / Demo1234!   (Visor)
"""

import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from app.core.database import SessionLocal
from app.models.activity import Activity
from app.models.activity_reminder import ActivityReminder
from app.models.client import Client
from app.models.contact import Contact
from app.models.opportunity import Opportunity
from app.models.opportunity_stage import OpportunityStage
from app.models.opportunity_stage_history import OpportunityStageHistory
from app.models.pipeline import Pipeline
from app.models.product import Product
from app.models.product_catalog import Brand, MeasurementUnit, ProductCategory
from app.models.purchase_order import PurchaseOrder, PurchaseOrderItem
from app.models.quote import Quote, QuoteItem
from app.models.role import Role
from app.models.supplier import Supplier, SupplierProduct
from app.models.supplier_payment import SupplierPayment
from app.models.delivery import Delivery, DeliveryItem
from app.models.finance import CommissionPayment, OperationExpense
from app.models.client_payment import ClientPayment
from app.models.inventory import InventoryMovement
from app.models.tenant import Tenant
from app.models.user import User
from app.security.password import hash_password
from app.services import inventory, payables
from app.services import profitability

MARKER_EMAIL = "compras@demo-abarrotes-lupita.mx"
DEMO_ORDER_NOTE = "Orden de compra de prueba."
DEMO_PAYMENT_NOTE = "Pago de prueba."
DEMO_OPERATION_NOTE = "Dato de prueba."
DEMO_COLLECTION_NOTE = "Cobro de prueba."
DEMO_QUOTE_NOTE = "Precios sujetos a disponibilidad. Entrega de 3 a 5 días hábiles."
DEMO_PASSWORD = "Demo1234!"
MONEY = Decimal("0.01")
rng = random.Random(20261127)
TODAY = date.today()
NOW = datetime.now(timezone.utc)


def money(value) -> Decimal:
    return Decimal(value).quantize(MONEY, ROUND_HALF_UP)


def get_or_create(db, model, tenant_id, lookup: dict, **values):
    item = db.query(model).filter_by(tenant_id=tenant_id, **lookup).first()
    if item:
        return item
    item = model(tenant_id=tenant_id, **lookup, **values)
    db.add(item)
    db.flush()
    return item


# --------------------------------------------------------------------------- datos
USERS = [
    ("ana.lopez@flowdesk-demo.mx", "Ana López", "member"),
    ("carlos.mendez@flowdesk-demo.mx", "Carlos Méndez", "member"),
    ("sofia.ruiz@flowdesk-demo.mx", "Sofía Ruiz", "viewer"),
]

BRANDS = ["Lenovo", "HP", "Dell", "Cisco", "Microsoft", "Logitech", "APC", "Ubiquiti"]

CATEGORIES = [
    ("Laptops", "Equipos portátiles para oficina y uso profesional"),
    ("Escritorio", "Computadoras de escritorio y todo en uno"),
    ("Redes", "Switches, routers y puntos de acceso"),
    ("Periféricos", "Monitores, teclados, mouse y accesorios"),
    ("Software", "Licencias y suscripciones"),
    ("Servicios", "Instalación, soporte y consultoría"),
    ("Energía", "No-breaks y reguladores"),
]

# (sku, nombre, categoría, marca, unidad, tipo, precio, moneda)
PRODUCTS = [
    ("LAP-TP-E14", "Laptop ThinkPad E14 Gen 5 i5 16GB 512GB", "Laptops", "Lenovo", "piece", "product", 18999, "MXN"),
    ("LAP-TP-T14", "Laptop ThinkPad T14 Gen 4 i7 32GB 1TB", "Laptops", "Lenovo", "piece", "product", 32499, "MXN"),
    ("LAP-IP-5", "Laptop IdeaPad Slim 5 Ryzen 7 16GB", "Laptops", "Lenovo", "piece", "product", 15499, "MXN"),
    ("LAP-HP-440", "Laptop HP ProBook 440 G10 i5", "Laptops", "HP", "piece", "product", 17250, "MXN"),
    ("LAP-DL-5440", "Laptop Dell Latitude 5440 i7", "Laptops", "Dell", "piece", "product", 26900, "MXN"),
    ("DSK-TC-M70", "Desktop ThinkCentre M70q Tiny i5", "Escritorio", "Lenovo", "piece", "product", 13999, "MXN"),
    ("DSK-AIO-24", "Todo en uno IdeaCentre AIO 24\" i5", "Escritorio", "Lenovo", "piece", "product", 16799, "MXN"),
    ("NET-CSW-24", "Switch Cisco CBS250 24 puertos PoE", "Redes", "Cisco", "piece", "product", 9850, "MXN"),
    ("NET-UBI-AP", "Access Point Ubiquiti UniFi U6 Lite", "Redes", "Ubiquiti", "piece", "product", 2890, "MXN"),
    ("NET-UBI-GW", "Gateway Ubiquiti UniFi Dream Machine", "Redes", "Ubiquiti", "piece", "product", 7450, "MXN"),
    ("PER-MON-27", "Monitor ThinkVision 27\" QHD", "Periféricos", "Lenovo", "piece", "product", 6299, "MXN"),
    ("PER-LOG-MK", "Kit teclado y mouse Logitech MK540", "Periféricos", "Logitech", "piece", "product", 899, "MXN"),
    ("PER-LOG-CAM", "Cámara web Logitech C920 HD Pro", "Periféricos", "Logitech", "piece", "product", 1490, "MXN"),
    ("PER-DOCK", "Docking ThinkPad USB-C Gen 2", "Periféricos", "Lenovo", "piece", "product", 4350, "MXN"),
    ("ENE-APC-1500", "No-break APC Back-UPS 1500VA", "Energía", "APC", "piece", "product", 5290, "MXN"),
    ("SW-M365-BS", "Microsoft 365 Business Standard (anual)", "Software", "Microsoft", "license", "product", 2650, "MXN"),
    ("SW-WIN-PRO", "Windows 11 Pro (licencia)", "Software", "Microsoft", "license", "product", 4199, "MXN"),
    ("SW-M365-USD", "Microsoft 365 E3 (anual, USD)", "Software", "Microsoft", "license", "product", 432, "USD"),
    ("SRV-INST", "Instalación y configuración de equipo", "Servicios", None, "service", "service", 650, "MXN"),
    ("SRV-HORA", "Hora de soporte técnico en sitio", "Servicios", None, "hour", "service", 480, "MXN"),
    ("SRV-POL-MES", "Póliza de soporte mensual (10 equipos)", "Servicios", None, "month", "service", 5800, "MXN"),
    ("SRV-CABLEADO", "Cableado estructurado por nodo Cat6", "Servicios", None, "service", "service", 1150, "MXN"),
    ("SRV-CONS-DIA", "Día de consultoría en infraestructura", "Servicios", None, "day", "service", 7200, "MXN"),
    ("PKG-OFICINA", "Paquete oficina: laptop + monitor + kit", "Laptops", "Lenovo", "package", "product", 25500, "MXN"),
]

# (empresa, contacto, correo, teléfono, estado, notas)
CLIENTS = [
    ("Abarrotes Lupita S.A. de C.V.", "Guadalupe Hernández", MARKER_EMAIL, "771 123 4567", "active", "Cliente desde 2024, paga a 30 días."),
    ("Constructora del Valle", "Ricardo Torres", "rtorres@constructoradelvalle.mx", "771 234 5678", "active", None),
    ("Clínica Santa Fe", "Dra. Mariana Castillo", "administracion@clinicasantafe.mx", "771 345 6789", "active", "Requiere factura con complemento de pago."),
    ("Despacho Contable Ibarra", "Luis Ibarra", "luis@contableibarra.mx", "771 456 7890", "active", None),
    ("Escuela Primaria Benito Juárez", "Mtra. Rosa Delgado", "direccion@primariabj.edu.mx", "771 567 8901", "active", "Compras por licitación."),
    ("Transportes Rápidos del Centro", "Jorge Salinas", "jsalinas@trc.com.mx", "771 678 9012", "active", None),
    ("Hotel Real de Minas", "Patricia Gómez", "sistemas@hotelrealdeminas.mx", "771 789 0123", "active", None),
    ("Farmacias El Ahorro Local", "Héctor Ramírez", "hramirez@farmaciaslocal.mx", "771 890 1234", "active", None),
    ("Agencia Creativa Pixel", "Valeria Núñez", "valeria@pixelagencia.mx", "55 1234 5678", "active", "Usan Mac y PC, ojo con compatibilidad."),
    ("Municipio de Tula", "Ing. Fernando Ortiz", "ti@tula.gob.mx", "773 123 4567", "active", None),
    ("Restaurante La Hacienda", "Andrés Morales", "gerencia@lahacienda.mx", "771 901 2345", "inactive", "Cerró sucursal centro."),
    ("Taller Mecánico Hermanos Cruz", "Miguel Cruz", "taller@hermanoscruz.mx", "771 012 3456", "active", None),
    ("Universidad Tecnológica Huasteca", "Mtro. Raúl Vega", "compras@uthuasteca.edu.mx", "789 123 4567", "active", None),
    ("Grupo Inmobiliario Altavista", "Daniela Reyes", "dreyes@altavista.mx", "55 2345 6789", "active", None),
    ("Laboratorio Clínico Vida", "Q.F.B. Elena Paredes", "contacto@labvida.mx", "771 111 2222", "inactive", None),
]

EXTRA_CONTACTS = [
    ("Pedro Sánchez", "Encargado de compras"),
    ("Karla Jiménez", "Contadora"),
    ("Tomás Aguilar", "Responsable de sistemas"),
    ("Brenda Flores", "Asistente de dirección"),
]

# (empresa, rfc, contacto, correo, teléfono, condiciones, días crédito, entrega, moneda, [skus])
SUPPLIERS = [
    ("Ingram Micro México", "IMM901231AB1", "Laura Pineda", "lpineda@ingram-demo.mx", "55 5000 1000", "credit", 30, 3, "MXN",
     ["LAP-TP-E14", "LAP-TP-T14", "LAP-IP-5", "DSK-TC-M70", "DSK-AIO-24", "PER-MON-27", "PER-DOCK", "PKG-OFICINA"]),
    ("CT Internacional", "CTI950615XY2", "Roberto Lara", "rlara@ct-demo.mx", "662 200 3000", "credit", 15, 2, "MXN",
     ["LAP-HP-440", "LAP-DL-5440", "PER-LOG-MK", "PER-LOG-CAM", "ENE-APC-1500", "LAP-TP-E14"]),
    ("Syscom", "SYS981120QW3", "Marcela Ochoa", "mochoa@syscom-demo.mx", "614 400 5000", "cash", 0, 4, "MXN",
     ["NET-CSW-24", "NET-UBI-AP", "NET-UBI-GW", "ENE-APC-1500"]),
    ("Licencias Cloud MX", "LCM100301ER4", "Iván Paz", "ivan@licenciascloud-demo.mx", "55 6000 7000", "advance", 0, 1, "MXN",
     ["SW-M365-BS", "SW-WIN-PRO"]),
    ("Distribuidora Tecnológica del Bajío", "DTB120815TY5", "Gabriela Soto", "gsoto@dtbajio-demo.mx", "477 300 4000", "credit", 45, 7, "MXN",
     ["PER-MON-27", "PER-LOG-MK", "NET-UBI-AP"]),
]

OPPORTUNITY_NAMES = [
    "Renovación de laptops área administrativa", "Red inalámbrica para oficinas", "Póliza de soporte anual",
    "Equipamiento de aula de cómputo", "Migración a Microsoft 365", "Cableado estructurado nuevo edificio",
    "Monitores para diseño", "No-breaks para sucursales", "Licencias Windows 11 Pro", "Equipos para recepción",
    "Consultoría de infraestructura", "Laptops para vendedores de campo", "Switch PoE y cámaras",
    "Kit de videoconferencia sala de juntas", "Reemplazo de equipos de escritorio", "Ampliación de red WiFi",
    "Estaciones de trabajo para contabilidad", "Soporte técnico por horas", "Docking stations para home office",
    "Licencias para nuevo personal", "Equipo para punto de venta", "Actualización servidor y respaldo",
]

LOSS_REASONS = ["price", "no_response", "competitor", "budget_cancelled", "not_qualified", "other"]

ACTIVITY_TEMPLATES = {
    "call": ["Llamada de seguimiento", "Confirmar recepción de cotización", "Llamada para resolver dudas técnicas"],
    "email": ["Enviar ficha técnica", "Enviar propuesta actualizada", "Correo de agradecimiento"],
    "meeting": ["Visita en sitio para levantamiento", "Reunión de presentación", "Demo de equipos"],
    "task": ["Preparar cotización", "Revisar existencias con proveedor", "Dar de alta en portal de proveedores"],
}


# --------------------------------------------------------------------------- seed
def seed(slug: str) -> None:
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).filter(Tenant.slug == slug).first()
        if not tenant:
            print(f"[demo] No existe la empresa con slug '{slug}'.")
            return
        tid = tenant.id
        if db.query(Client).filter_by(tenant_id=tid, email=MARKER_EMAIL).first():
            print(f"[demo] '{tenant.name}' ya tiene datos de prueba; no se crea nada.")
            return

        # Datos de la empresa (solo los que estén vacíos).
        for field, value in {
            "legal_name": f"{tenant.name} Soluciones TI S.A. de C.V.", "tax_id": "LSO200101AB1",
            "contact_email": "ventas@flowdesk-demo.mx", "contact_phone": "771 700 8000",
            "website": "https://flowdesk-demo.mx", "address_line": "Av. Juárez 120, Col. Centro",
            "city": "Pachuca", "state": "Hidalgo", "postal_code": "42000",
            "payment_instructions": "Transferencia a BBVA cuenta CLABE de prueba. Enviar comprobante a ventas.",
        }.items():
            if not getattr(tenant, field):
                setattr(tenant, field, value)

        # ---- usuarios
        roles = {r.template_key: r for r in db.query(Role).filter_by(tenant_id=tid).all() if r.template_key}
        sellers = db.query(User).filter_by(tenant_id=tid, status="active").all()
        for email, name, role_key in USERS:
            user = db.query(User).filter_by(tenant_id=tid, email=email).first()
            if not user:
                user = User(tenant_id=tid, email=email, full_name=name, role_id=roles[role_key].id,
                            status="active", hashed_password=hash_password(DEMO_PASSWORD),
                            activated_at=NOW - timedelta(days=rng.randint(20, 90)))
                db.add(user)
                db.flush()
            if role_key == "member":
                sellers.append(user)

        # ---- catálogo
        brands = {name: get_or_create(db, Brand, tid, {"name": name}, is_active=True) for name in BRANDS}
        categories = {name: get_or_create(db, ProductCategory, tid, {"name": name}, description=desc, is_active=True)
                      for name, desc in CATEGORIES}
        units = {u.key: u for u in db.query(MeasurementUnit).filter_by(tenant_id=tid).all()}
        products = {}
        for sku, name, cat, brand, unit, item_type, price, currency in PRODUCTS:
            products[sku] = get_or_create(
                db, Product, tid, {"sku": sku}, name=name, description=f"{name}. Garantía del fabricante.",
                category_id=categories[cat].id, brand_id=brands[brand].id if brand else None,
                item_type=item_type, unit=unit, unit_id=units[unit].id, base_price=money(price),
                currency=currency, tax_rate=Decimal("16"), status="active",
            )

        # ---- clientes y contactos
        clients = []
        for company, contact, email, phone, status, notes in CLIENTS:
            client = Client(tenant_id=tid, company_name=company, contact_name=contact, email=email,
                            phone=phone, status=status, notes=notes)
            db.add(client)
            db.flush()
            db.add(Contact(tenant_id=tid, client_id=client.id, full_name=contact, job_title="Director(a) general",
                           email=email, phone=phone, is_primary=True))
            domain = email.split("@")[1]
            for full_name, title in rng.sample(EXTRA_CONTACTS, rng.randint(0, 2)):
                first = full_name.split()[0].lower().replace("á", "a").replace("é", "e").replace("ó", "o")
                db.add(Contact(tenant_id=tid, client_id=client.id, full_name=full_name, job_title=title,
                               email=f"{first}@{domain}", phone=f"771 {rng.randint(100, 999)} {rng.randint(1000, 9999)}",
                               is_primary=False))
            clients.append(client)
        active_clients = [c for c in clients if c.status == "active"]

        # ---- proveedores
        suppliers = []
        supplier_by_sku = {}
        for company, rfc, contact, email, phone, terms, days, lead, currency, skus in SUPPLIERS:
            supplier = Supplier(tenant_id=tid, company_name=company, tax_id=rfc, contact_name=contact, email=email,
                                phone=phone, website=f"https://{email.split('@')[1]}", address="Domicilio fiscal de prueba",
                                payment_terms=terms, credit_days=days, lead_time_days=lead, currency=currency,
                                status="active")
            db.add(supplier)
            db.flush()
            for sku in skus:
                product = products[sku]
                cost = money(product.base_price * Decimal(rng.uniform(0.68, 0.85)))
                db.add(SupplierProduct(tenant_id=tid, supplier_id=supplier.id, product_id=product.id,
                                       supplier_sku=f"{company[:3].upper()}-{sku}", cost=cost, currency=product.currency,
                                       lead_time_days=lead, min_order_quantity=Decimal("1")))
                supplier_by_sku.setdefault(sku, (supplier, cost))
            suppliers.append(supplier)

        # ---- oportunidades
        pipelines = db.query(Pipeline).filter_by(tenant_id=tid, is_active=True).all()
        stages_by_pipeline = {
            p.id: db.query(OpportunityStage).filter_by(tenant_id=tid, pipeline_id=p.id, is_active=True)
            .order_by(OpportunityStage.position).all()
            for p in pipelines
        }
        default_pipeline = next((p for p in pipelines if p.is_default), pipelines[0])
        opportunities = []
        for index, name in enumerate(OPPORTUNITY_NAMES):
            pipeline = default_pipeline if index % 4 else rng.choice(pipelines)
            stages = stages_by_pipeline[pipeline.id]
            normal = [s for s in stages if s.stage_type == "normal"]
            won = next(s for s in stages if s.stage_type == "won")
            lost = next(s for s in stages if s.stage_type == "lost")
            target = rng.choices([*normal, won, lost], weights=[3] * len(normal) + [3, 2])[0]
            client = rng.choice(active_clients)
            created = NOW - timedelta(days=rng.randint(5, 120))
            opp = Opportunity(
                tenant_id=tid, client_id=client.id, pipeline_id=pipeline.id, owner_user_id=rng.choice(sellers).id,
                name=f"{name} – {client.company_name.split()[0]}", amount=money(rng.randrange(15000, 450000, 500)),
                currency="MXN", stage=target.key, probability=target.default_probability,
                expected_close_date=TODAY + timedelta(days=rng.randint(-20, 90)),
                notes="Oportunidad generada con datos de prueba.",
            )
            if target.stage_type == "lost":
                opp.loss_reason = rng.choice(LOSS_REASONS)
                opp.loss_detail = "El cliente decidió no continuar por ahora."
            if target.stage_type in ("won", "lost"):
                opp.closed_at = created + timedelta(days=rng.randint(3, 30))
            db.add(opp)
            db.flush()
            opp.created_at = created
            # Historial: recorre las etapas normales hasta la actual.
            path = normal[: normal.index(target) + 1] if target in normal else normal[: rng.randint(1, len(normal))] + [target]
            previous = None
            for step, stage in enumerate(path):
                db.add(OpportunityStageHistory(
                    tenant_id=tid, opportunity_id=opp.id, from_stage_key=previous, to_stage_key=stage.key,
                    probability=stage.default_probability, expected_close_date=opp.expected_close_date,
                    note=None if step == 0 else f"Avanza a {stage.name}", changed_by_user_id=opp.owner_user_id,
                ))
                previous = stage.key
            opportunities.append((opp, target))
        # Un par archivadas.
        for opp, _ in opportunities[-2:]:
            opp.archived_at = NOW - timedelta(days=2)

        # ---- actividades
        for _ in range(40):
            opp, _stage = rng.choice(opportunities)
            kind = rng.choice(list(ACTIVITY_TEMPLATES))
            offset = rng.randint(-30, 21)
            scheduled = datetime.combine(TODAY + timedelta(days=offset), time(rng.randint(15, 23), rng.choice([0, 30])),
                                         tzinfo=timezone.utc)
            if scheduled < NOW:
                status = rng.choices(["completed", "pending", "cancelled"], weights=[7, 2, 1])[0]
            else:
                status = "pending"
            activity = Activity(
                tenant_id=tid, client_id=opp.client_id, opportunity_id=opp.id if rng.random() < 0.8 else None,
                owner_user_id=opp.owner_user_id, activity_type=kind, title=rng.choice(ACTIVITY_TEMPLATES[kind]),
                description="Actividad de prueba.", scheduled_at=scheduled, status=status,
                completed_at=scheduled + timedelta(minutes=30) if status == "completed" else None,
            )
            db.add(activity)
            db.flush()
            if status == "pending" and scheduled > NOW + timedelta(hours=2) and rng.random() < 0.5:
                db.add(ActivityReminder(tenant_id=tid, activity_id=activity.id, minutes_before=60,
                                        remind_at=scheduled - timedelta(minutes=60)))

        # ---- cotizaciones
        mxn_products = [p for p in products.values() if p.currency == "MXN"]
        sequence = (db.query(Quote.sequence).filter_by(tenant_id=tid).order_by(Quote.sequence.desc()).limit(1).scalar() or 0)
        validity = tenant.quote_validity_days or 15
        accepted_quotes = []
        for index in range(18):
            opp, stage = opportunities[index % len(opportunities)]
            if stage.stage_type == "won":
                status = "accepted"
            elif stage.stage_type == "lost":
                status = "rejected"
            else:
                status = rng.choice(["draft", "sent", "sent", "accepted"])
            issue = TODAY - timedelta(days=rng.randint(0, 60))
            if status == "sent" and index % 5 == 0:
                issue = TODAY - timedelta(days=validity + 10)  # se mostrará como vencida
            sequence += 1
            quote = Quote(tenant_id=tid, sequence=sequence, prefix=tenant.quote_prefix or "COT", client_id=opp.client_id,
                          opportunity_id=opp.id, owner_user_id=opp.owner_user_id, issue_date=issue,
                          valid_until=issue + timedelta(days=validity), currency="MXN", tax_rate=0, status=status,
                          notes=DEMO_QUOTE_NOTE)
            subtotal = discount_total = Decimal("0")
            for position, product in enumerate(rng.sample(mxn_products, rng.randint(1, 5)), 1):
                qty = Decimal(rng.choice([1, 1, 2, 3, 5, 10]))
                disc = Decimal(rng.choice([0, 0, 0, 5, 10]))
                gross = money(qty * product.base_price)
                disc_amount = money(gross * disc / 100)
                quote.items.append(QuoteItem(product_id=product.id, position=position, description=product.name,
                                             quantity=qty, unit_price=product.base_price, gross_amount=gross,
                                             discount_percent=disc, discount_amount=disc_amount, amount=gross - disc_amount))
                subtotal += gross
                discount_total += disc_amount
            quote.subtotal, quote.discount, quote.tax = money(subtotal), money(discount_total), Decimal("0")
            quote.total = money(subtotal - discount_total)
            db.add(quote)
            db.flush()
            if status == "accepted":
                accepted_quotes.append(quote)

        # ---- órdenes de compra
        po_sequence = (db.query(PurchaseOrder.sequence).filter_by(tenant_id=tid)
                       .order_by(PurchaseOrder.sequence.desc()).limit(1).scalar() or 0)
        po_statuses = ["draft", "sent", "partial", "received", "received", "cancelled"]

        def build_order(supplier, lines, quote=None, status="draft"):
            nonlocal po_sequence
            po_sequence += 1
            issue = (quote.issue_date + timedelta(days=2)) if quote else TODAY - timedelta(days=rng.randint(0, 40))
            order = PurchaseOrder(tenant_id=tid, sequence=po_sequence, prefix="OC", supplier_id=supplier.id,
                                  quote_id=quote.id if quote else None, owner_user_id=rng.choice(sellers).id,
                                  issue_date=issue, expected_date=issue + timedelta(days=supplier.lead_time_days or 5),
                                  currency="MXN", payment_terms=supplier.payment_terms, credit_days=supplier.credit_days,
                                  status=status, notes=DEMO_ORDER_NOTE)
            subtotal = tax = Decimal("0")
            for position, (product, qty, cost, quote_item_id) in enumerate(lines, 1):
                amount = money(qty * cost)
                received = {"received": qty, "partial": (qty / 2).to_integral_value() or Decimal("0")}.get(status, Decimal("0"))
                order.items.append(PurchaseOrderItem(product_id=product.id, quote_item_id=quote_item_id, position=position,
                                                     description=product.name, supplier_sku=f"SKU-{product.sku}",
                                                     quantity=qty, unit_cost=cost, tax_rate=product.tax_rate,
                                                     amount=amount, received_quantity=received))
                subtotal += amount
                tax += amount * product.tax_rate / 100
            order.subtotal, order.tax = money(subtotal), money(tax)
            order.total = order.subtotal + order.tax
            db.add(order)

        for index, quote in enumerate(accepted_quotes[:6]):
            groups = {}
            for item in quote.items:
                found = supplier_by_sku.get(item.product.sku if item.product else "")
                if found:
                    groups.setdefault(found[0].id, (found[0], []))[1].append((item.product, item.quantity, found[1], item.id))
            for supplier, lines in groups.values():
                build_order(supplier, lines, quote, po_statuses[index % len(po_statuses)])
        # Órdenes sueltas para reponer existencias.
        for index, supplier in enumerate(suppliers):
            skus = [sku for sku, (s, _) in supplier_by_sku.items() if s.id == supplier.id]
            if not skus:
                continue
            lines = [(products[sku], Decimal(rng.choice([2, 5, 10])), supplier_by_sku[sku][1], None)
                     for sku in rng.sample(skus, min(len(skus), rng.randint(1, 3)))]
            build_order(supplier, lines, None, po_statuses[(index + 2) % len(po_statuses)])

        db.flush()
        add_demo_payments(db, tid)
        db.flush()
        add_demo_collections(db, tid)
        db.flush()
        add_demo_operations(db, tid)
        db.commit()
        print(
            f"[demo] '{tenant.name}' lista: {len(clients)} clientes, {len(products)} productos, "
            f"{len(suppliers)} proveedores, {len(opportunities)} oportunidades, 40 actividades, "
            f"18 cotizaciones, {po_sequence} órdenes de compra (folio máx.)."
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def add_demo_payments(db, tenant_id) -> int:
    """Pagos de prueba para que cuentas por pagar no muestre todo vencido.

    Solo toca órdenes demo (nota DEMO_ORDER_NOTE) enviadas o recibidas que aún
    no tienen pagos:
    - Recibida: pagada completa en su vencimiento (o hoy, si vence después).
    - Recibida parcialmente: anticipo del 50 %.
    - Enviada con condición de anticipo: pagada completa al emitirse.
    - Enviada a crédito o contado: sin pagos (queda por pagar).
    """
    orders = db.query(PurchaseOrder).filter(
        PurchaseOrder.tenant_id == tenant_id,
        PurchaseOrder.notes == DEMO_ORDER_NOTE,
        PurchaseOrder.status.in_(["sent", "partial", "received"]),
    ).order_by(PurchaseOrder.sequence).all()
    created = 0
    for order in orders:
        if order.payments:
            continue
        if order.status == "received":
            amount, paid_on = order.total, min(payables.due_date(order), TODAY)
        elif order.status == "partial":
            amount, paid_on = money(order.total / 2), min(order.issue_date + timedelta(days=3), TODAY)
        elif order.payment_terms == "advance":
            amount, paid_on = order.total, order.issue_date
        else:
            continue
        if amount <= 0:
            continue
        order.payments.append(SupplierPayment(
            tenant_id=tenant_id, supplier_id=order.supplier_id, payment_date=max(paid_on, order.issue_date),
            amount=amount, currency=order.currency, method="transfer",
            reference=f"SPEI-DEMO-{order.sequence:04d}", notes=DEMO_PAYMENT_NOTE, status="applied",
        ))
        created += 1
    return created


def add_demo_operations(db, tenant_id) -> dict:
    """Inventario, entregas, gastos y una comisión de prueba (idempotente).

    - Recepciones de órdenes demo sin entrada de inventario → entradas.
    - Existencia mínima en algunos productos (uno queda "por reabastecer").
    - Para las cotizaciones aceptadas sin entregas: la primera se entrega (si
      hay existencias) y la segunda queda programada para mañana.
    - Un gasto de flete en las dos primeras operaciones y la comisión
      liquidada de la primera.
    """
    created = {"entradas": 0, "minimos": 0, "entregas": 0, "gastos": 0, "comisiones": 0}
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).one()
    actor = db.query(User).filter_by(tenant_id=tenant_id, status="active").first()

    orders = db.query(PurchaseOrder).filter(
        PurchaseOrder.tenant_id == tenant_id,
        PurchaseOrder.notes == DEMO_ORDER_NOTE,
        PurchaseOrder.status.in_(["partial", "received"]),
    ).order_by(PurchaseOrder.sequence).all()
    for order in orders:
        if db.query(InventoryMovement.id).filter(InventoryMovement.purchase_order_id == order.id).first():
            continue
        folio = f"{order.prefix or 'OC'}-{order.issue_date.year}-{order.sequence:04d}"
        for item in order.items:
            if item.received_quantity > 0 and inventory.tracks_stock(item.product):
                inventory.apply_movement(
                    db, item.product, item.received_quantity, movement_type="in", source="purchase_receipt",
                    tenant_id=tenant_id, user_id=actor.id if actor else None,
                    movement_date=min(order.expected_date or order.issue_date, TODAY),
                    unit_cost=item.unit_cost, currency=order.currency, purchase_order_id=order.id, reference=folio,
                )
                created["entradas"] += 1
    db.flush()

    has_minimums = db.query(Product.id).filter(Product.tenant_id == tenant_id, Product.min_stock > 0).first()
    stocked = [] if has_minimums else db.query(Product).filter(
        Product.tenant_id == tenant_id, Product.item_type == "product", Product.stock_quantity > 0,
    ).order_by(Product.stock_quantity, Product.name).all()
    if stocked:
        # El de menor existencia queda justo en su mínimo (aviso de reabastecer);
        # a otros cinco se les pone un mínimo que todavía no alcanzan.
        stocked[0].min_stock = stocked[0].stock_quantity
        created["minimos"] += 1
        for product in [p for p in stocked[1:] if p.stock_quantity > 2][:5]:
            product.min_stock = Decimal("2")
            created["minimos"] += 1

    # Solo cotizaciones creadas por este script (no toca las capturadas a mano).
    quotes = db.query(Quote).filter(
        Quote.tenant_id == tenant_id, Quote.status == "accepted", Quote.notes == DEMO_QUOTE_NOTE,
    ).order_by(Quote.sequence).all()
    sequence = db.query(Delivery.sequence).filter_by(tenant_id=tenant_id).order_by(Delivery.sequence.desc()).limit(1).scalar() or 0
    has_demo_deliveries = db.query(Delivery.id).filter(
        Delivery.tenant_id == tenant_id, Delivery.notes == DEMO_OPERATION_NOTE,
    ).first()
    candidates = [] if has_demo_deliveries else [
        q for q in quotes if not db.query(Delivery.id).filter(Delivery.quote_id == q.id).first()
    ]
    delivered_one = scheduled_one = False
    for quote in candidates:
        lines = [i for i in quote.items if i.quantity > 0]
        stock_ok = all(
            not inventory.tracks_stock(i.product) or i.product.stock_quantity >= i.quantity for i in lines
        )
        if not delivered_one and not stock_ok:
            continue
        sequence += 1
        delivery = Delivery(
            tenant_id=tenant_id, sequence=sequence, prefix="ENT", quote_id=quote.id, client_id=quote.client_id,
            owner_user_id=quote.owner_user_id, address="Av. Revolución 300, Col. Centro, Pachuca, Hgo.",
            contact_name=quote.client.contact_name, contact_phone=quote.client.phone, notes=DEMO_OPERATION_NOTE,
            scheduled_date=TODAY if not delivered_one else TODAY + timedelta(days=1), status="scheduled",
            items=[
                DeliveryItem(quote_item_id=i.id, product_id=i.product_id, position=n, description=i.description,
                             quantity=i.quantity)
                for n, i in enumerate(lines, 1)
            ],
        )
        db.add(delivery)
        db.flush()
        if not delivered_one:
            folio = f"ENT-{TODAY.year}-{sequence:04d}"
            for item in delivery.items:
                if inventory.tracks_stock(item.product):
                    inventory.apply_movement(
                        db, item.product, -item.quantity, movement_type="out", source="delivery",
                        tenant_id=tenant_id, user_id=actor.id if actor else None, movement_date=TODAY,
                        delivery_id=delivery.id, reference=folio, notes=f"Entrega a {quote.client.company_name}",
                    )
            delivery.status = "delivered"
            delivery.delivered_at = NOW
            delivery.received_by = quote.client.contact_name
            delivered_one = True
        else:
            scheduled_one = True
        created["entregas"] += 1
        if delivered_one and scheduled_one:
            break

    for quote in quotes[:2]:
        if db.query(OperationExpense.id).filter(OperationExpense.quote_id == quote.id).first():
            continue
        db.add(OperationExpense(
            tenant_id=tenant_id, quote_id=quote.id, expense_date=quote.issue_date + timedelta(days=3),
            category="freight", description="Flete de entrega", amount=money(quote.total * Decimal("0.02") or 350),
            currency=quote.currency, notes=DEMO_OPERATION_NOTE,
        ))
        created["gastos"] += 1
    db.flush()

    if quotes and not db.query(CommissionPayment.id).filter(CommissionPayment.tenant_id == tenant_id).first():
        # La comisión liquidada de ejemplo es la de una operación con costo completo.
        complete = [op for op in profitability.operations(db, tenant, quotes) if not op.has_missing_cost]
        op = complete[0] if complete else None
        if op and op.commission_amount > 0:
            db.add(CommissionPayment(
                tenant_id=tenant_id, quote_id=op.quote.id, user_id=op.quote.owner_user_id, basis=op.commission_basis,
                base_amount=op.commission_base, rate=op.commission_rate, amount=op.commission_amount,
                currency=op.currency, paid_date=TODAY, reference="NOMINA-DEMO", notes=DEMO_OPERATION_NOTE,
                status="applied",
            ))
            created["comisiones"] += 1
    return created


def add_demo_collections(db, tenant_id) -> int:
    """Cobros de prueba de las ventas demo (idempotente).

    - Condiciones de pago de clientes demo: la mitad a crédito 30 días.
    - Ventas con comisión ya liquidada: cobradas por completo (la comisión solo
      se liquida con la venta cobrada).
    - Del resto, alternando: una cobrada completa, una con anticipo del 50 % y
      una sin cobrar.
    """
    if db.query(ClientPayment.id).filter(
        ClientPayment.tenant_id == tenant_id, ClientPayment.notes == DEMO_COLLECTION_NOTE
    ).first():
        return 0
    quotes = db.query(Quote).filter(
        Quote.tenant_id == tenant_id, Quote.status == "accepted", Quote.notes == DEMO_QUOTE_NOTE,
    ).order_by(Quote.sequence).all()
    for index, client in enumerate({q.client_id: q.client for q in quotes}.values()):
        if index % 2 == 0:
            client.payment_terms, client.credit_days = "credit", 30
    paid_commissions = {
        row[0] for row in db.query(CommissionPayment.quote_id).filter(
            CommissionPayment.tenant_id == tenant_id, CommissionPayment.status == "applied"
        ).all()
    }
    created = 0
    for index, quote in enumerate(quotes):
        plan = "full" if quote.id in paid_commissions else ("full", "half", "none")[index % 3]
        if plan == "none":
            continue
        amounts = [money(quote.total)] if plan == "full" else [money(quote.total / 2)]
        if plan == "full" and quote.id not in paid_commissions:
            half = money(quote.total / 2)
            amounts = [half, money(quote.total) - half]
        for n, amount in enumerate(amounts):
            db.add(ClientPayment(
                tenant_id=tenant_id, quote_id=quote.id, client_id=quote.client_id,
                payment_date=min(quote.issue_date + timedelta(days=5 + 20 * n), TODAY), amount=amount,
                currency=quote.currency, method="transfer", reference=f"SPEI-CLI-{quote.sequence:04d}-{n + 1}",
                notes=DEMO_COLLECTION_NOTE, status="applied",
            ))
            created += 1
    return created


def seed_collections(slug: str) -> None:
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).filter(Tenant.slug == slug).first()
        if not tenant:
            print(f"[demo] No existe la empresa con slug '{slug}'.")
            return
        created = add_demo_collections(db, tenant.id)
        db.commit()
        print(f"[demo] '{tenant.name}': {created} cobros de prueba agregados.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def seed_operations(slug: str) -> None:
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).filter(Tenant.slug == slug).first()
        if not tenant:
            print(f"[demo] No existe la empresa con slug '{slug}'.")
            return
        created = add_demo_operations(db, tenant.id)
        db.commit()
        print(f"[demo] '{tenant.name}': " + ", ".join(f"{v} {k}" for k, v in created.items()) + ".")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def seed_payments(slug: str) -> None:
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).filter(Tenant.slug == slug).first()
        if not tenant:
            print(f"[demo] No existe la empresa con slug '{slug}'.")
            return
        created = add_demo_payments(db, tenant.id)
        db.commit()
        print(f"[demo] '{tenant.name}': {created} pagos de prueba agregados.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    target = args[0] if args else "lenovo"
    if "--pagos" in sys.argv:
        seed_payments(target)
    elif "--operaciones" in sys.argv:
        seed_operations(target)
    elif "--cobros" in sys.argv:
        seed_collections(target)
    else:
        seed(target)
