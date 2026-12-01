"""Catálogo global de permisos y plantillas de roles por defecto.

- `PERMISSION_CATALOG` es la fuente de verdad de los permisos que existen en el
  sistema. Se refleja en la tabla `permissions` (migración + sincronización al
  arrancar la API), así `role_permissions` siempre apunta a un permiso real.
- `ROLE_TEMPLATES` son los roles que se crean automáticamente para cada tenant
  nuevo. Cada tenant recibe SU PROPIA copia (tabla `roles` con su tenant_id):
  los roles de un tenant nunca son visibles ni utilizables por otro.
"""

# (código, módulo, descripción)
PERMISSION_CATALOG: tuple[tuple[str, str, str], ...] = (
    ("dashboard.view", "dashboard", "Ver el resumen de inicio"),
    ("users.view", "users", "Ver integrantes de la empresa"),
    ("users.invite", "users", "Invitar usuarios"),
    ("users.update", "users", "Cambiar el rol de un usuario"),
    ("users.delete", "users", "Activar o desactivar usuarios"),
    ("roles.view", "roles", "Ver roles y permisos"),
    ("roles.create", "roles", "Crear roles"),
    ("roles.update", "roles", "Editar roles"),
    ("roles.delete", "roles", "Eliminar roles"),
    ("clients.view", "clients", "Ver clientes"),
    ("clients.create", "clients", "Crear clientes"),
    ("clients.update", "clients", "Editar clientes"),
    ("clients.delete", "clients", "Eliminar clientes"),
    ("opportunities.view", "opportunities", "Ver oportunidades"),
    ("opportunities.create", "opportunities", "Crear oportunidades"),
    ("opportunities.update", "opportunities", "Editar oportunidades"),
    ("opportunities.close", "opportunities", "Cerrar oportunidades"),
    ("opportunities.archive", "opportunities", "Archivar oportunidades"),
    ("activities.view", "activities", "Ver las actividades de todo el equipo"),
    ("activities.create", "activities", "Crear actividades"),
    ("activities.update", "activities", "Editar actividades"),
    ("activities.complete", "activities", "Completar actividades"),
    ("quotes.view", "quotes", "Ver cotizaciones"),
    ("quotes.create", "quotes", "Crear cotizaciones"),
    ("quotes.update", "quotes", "Editar cotizaciones"),
    ("quotes.status", "quotes", "Cambiar el estado de cotizaciones"),
    ("products.view", "products", "Ver productos y servicios"),
    ("products.create", "products", "Crear productos y servicios"),
    ("products.update", "products", "Editar productos y servicios"),
    ("products.delete", "products", "Desactivar productos y servicios"),
    ("suppliers.view", "suppliers", "Ver proveedores"),
    ("suppliers.create", "suppliers", "Crear proveedores"),
    ("suppliers.update", "suppliers", "Editar proveedores y sus precios de compra"),
    ("suppliers.delete", "suppliers", "Activar o desactivar proveedores"),
    ("purchase_orders.view", "purchase_orders", "Ver órdenes de compra"),
    ("purchase_orders.create", "purchase_orders", "Crear órdenes de compra"),
    ("purchase_orders.update", "purchase_orders", "Editar órdenes de compra en borrador"),
    ("purchase_orders.status", "purchase_orders", "Enviar o cancelar órdenes de compra"),
    ("purchase_orders.receive", "purchase_orders", "Registrar la recepción de mercancía"),
    ("payments.view", "payments", "Ver pagos a proveedores y cuentas por pagar"),
    ("payments.create", "payments", "Registrar pagos a proveedores"),
    ("payments.void", "payments", "Anular pagos a proveedores"),
    ("inventory.view", "inventory", "Ver existencias y movimientos de inventario"),
    ("inventory.adjust", "inventory", "Registrar entradas, salidas y ajustes de inventario"),
    ("deliveries.view", "deliveries", "Ver entregas a clientes y sus evidencias"),
    ("deliveries.create", "deliveries", "Programar entregas de cotizaciones aceptadas"),
    ("deliveries.update", "deliveries", "Actualizar entregas, subir evidencias y marcarlas como entregadas"),
    ("profitability.view", "profitability", "Ver costos, gastos, utilidad y comisiones de las operaciones"),
    ("expenses.manage", "expenses", "Registrar y eliminar gastos de operación"),
    ("commissions.manage", "commissions", "Configurar porcentajes y liquidar comisiones"),
    ("reports.view", "reports", "Ver y exportar reportes de compras, inventario, utilidad y comisiones"),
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
    ("collections.view", "collections", "Ver cobros de clientes y cuentas por cobrar"),
    ("collections.create", "collections", "Registrar cobros de clientes"),
    ("collections.void", "collections", "Anular cobros de clientes"),
    ("settings.view", "settings", "Ver la configuración de la empresa"),
    ("settings.update", "settings", "Editar la configuración de la empresa"),
    ("audit.view", "audit", "Ver la auditoría de la empresa"),
    ("audit.export", "audit", "Descargar el reporte de auditoría en PDF"),
)

PERMISSION_CODES: tuple[str, ...] = tuple(code for code, _module, _description in PERMISSION_CATALOG)

ADMIN_ROLE_KEY = "admin"
MEMBER_ROLE_KEY = "member"
VIEWER_ROLE_KEY = "viewer"

ROLE_TEMPLATES = (
    {
        "key": ADMIN_ROLE_KEY,
        "name": "Administrador",
        "description": "Control completo de la configuración y operación de la empresa.",
        # Protegido: no se puede renombrar, eliminar ni quitarle permisos.
        # Siempre tiene TODOS los permisos del catálogo.
        "is_protected": True,
        "permissions": PERMISSION_CODES,
    },
    {
        "key": MEMBER_ROLE_KEY,
        "name": "Miembro",
        "description": "Acceso básico a los módulos operativos asignados.",
        "is_protected": False,
        "permissions": (
            "dashboard.view",
            "clients.view",
            "opportunities.view",
            "activities.view",
            "activities.create",
            "activities.update",
            "activities.complete",
            "quotes.view",
            "products.view",
            "suppliers.view",
            "purchase_orders.view",
            "inventory.view",
            "deliveries.view",
            "leads.view",
            "leads.create",
            "leads.update",
            "leads.convert",
            "contracts.view",
            "tickets.view",
            "tickets.create",
            "tickets.update",
            "documents.view",
            "documents.upload",
            "collections.view",
        ),
    },
    {
        "key": VIEWER_ROLE_KEY,
        "name": "Visor",
        "description": "Solo consulta la información de la empresa, sin poder modificarla.",
        "is_protected": False,
        # La auditoría es información sensible: no se da por defecto al Visor.
        "permissions": tuple(
            code for code in PERMISSION_CODES if code.endswith(".view") and code != "audit.view"
        ),
    },
)
