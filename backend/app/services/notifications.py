"""Generación de notificaciones internas a partir de eventos del CRM.

Las notificaciones se derivan de actividades, cotizaciones y oportunidades del
usuario. La generación es idempotente gracias a `event_key`: un mismo evento
nunca produce dos notificaciones para el mismo usuario.
"""
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.activity import Activity
from app.models.notification import Notification
from app.models.opportunity import Opportunity
from app.models.purchase_order import PurchaseOrder
from app.models.quote import Quote
from app.models.user import User


def add_notification_if_missing(db: Session, user: User, event_key: str, kind: str, title: str,
                                message: str, route: str) -> Notification | None:
    """Agrega la notificación si el evento todavía no existe. Devuelve la nueva fila o None."""
    exists = db.query(Notification.id).filter(
        Notification.tenant_id == user.tenant_id,
        Notification.user_id == user.id,
        Notification.event_key == event_key,
    ).first()
    if exists:
        return None
    item = Notification(tenant_id=user.tenant_id, user_id=user.id, event_key=event_key,
        notification_type=kind, title=title[:160], message=message[:300], route=route, is_read=False)
    db.add(item)
    return item


def sync_user_notifications(db: Session, user: User) -> list[Notification]:
    """Crea las notificaciones nuevas del usuario y confirma la transacción."""
    created: list[Notification] = []

    def add(*args) -> None:
        item = add_notification_if_missing(db, user, *args)
        if item is not None:
            created.append(item)

    now = datetime.now(timezone.utc)
    activity_limit = now + timedelta(hours=24)
    activities = db.query(Activity).filter(
        Activity.tenant_id == user.tenant_id,
        Activity.owner_user_id == user.id,
        Activity.status == "pending",
        Activity.scheduled_at <= activity_limit,
    ).all()
    for item in activities:
        overdue = item.scheduled_at < now
        add(f"activity:{item.id}:due", "activity_overdue" if overdue else "activity_upcoming",
            "Actividad vencida" if overdue else "Actividad próxima",
            f"{item.title} · {item.subject_name}", activity_route(item.id))

    today = date.today()
    date_limit = today + timedelta(days=3)
    quotes = db.query(Quote).filter(
        Quote.tenant_id == user.tenant_id,
        Quote.owner_user_id == user.id,
        Quote.status.in_(["draft", "sent"]),
        Quote.valid_until.between(today, date_limit),
    ).all()
    for item in quotes:
        add(f"quote:{item.id}:expiry", "quote_expiring", "Cotización por vencer",
            f"{item.prefix}-{item.sequence:04d} vence el {item.valid_until.strftime('%d/%m/%Y')}",
            f"/panel/cotizaciones/{item.id}")

    opportunities = db.query(Opportunity).filter(
        Opportunity.tenant_id == user.tenant_id,
        Opportunity.owner_user_id == user.id,
        Opportunity.archived_at.is_(None),
        Opportunity.closed_at.is_(None),
        Opportunity.expected_close_date.between(today, date_limit),
    ).all()
    for item in opportunities:
        add(f"opportunity:{item.id}:close", "opportunity_closing", "Cierre estimado próximo",
            f"{item.name} · {item.expected_close_date.strftime('%d/%m/%Y')}", opportunity_route(item.id))

    add_payable_notifications(db, user, add)
    add_stock_notifications(db, user, add)
    add_delivery_notifications(db, user, add)
    add_contract_notifications(db, user, add)
    add_receivable_notifications(db, user, add)

    # Respaldo del despachador: si la API estuvo dormida, los recordatorios
    # vencidos del usuario se generan al consultar sus notificaciones.
    from app.services.activity_reminders import process_due_reminders
    process_due_reminders(db, user_id=user.id, now=now)
    db.commit()
    return created


# ---------------------------------------------------------------------------
# Cuentas por pagar
# ---------------------------------------------------------------------------

# Días de anticipación para avisar que un pago a proveedor está por vencer.
PAYABLE_NOTICE_DAYS = 3


def add_payable_notifications(db: Session, user: User, add) -> None:
    """Avisa a quien puede ver cuentas por pagar de los pagos a proveedor que
    vencen en los próximos días y, después, de los que ya vencieron.

    Cada orden genera como máximo un aviso "por vencer" y uno "vencido"
    (claves de evento distintas); si se paga antes, ya no se avisa.
    """
    from app.services import payables
    from app.services.access_control import get_user_permission_codes

    if "payments.view" not in get_user_permission_codes(user):
        return
    today = payables.local_today()
    orders = db.query(PurchaseOrder).filter(
        PurchaseOrder.tenant_id == user.tenant_id,
        PurchaseOrder.status.notin_(payables.NOT_PAYABLE),
    ).all()
    payable_ids = set()
    for order in orders:
        if not payables.is_payable(order):
            continue
        payable_ids.add(str(order.id))
        due = payables.due_date(order)
        days = (due - today).days
        if days > PAYABLE_NOTICE_DAYS:
            continue
        folio = f"{order.prefix or 'OC'}-{order.issue_date.year}-{order.sequence:04d}"
        amount = f"${payables.balance(order):,.2f} {order.currency}"
        supplier = order.supplier.company_name if order.supplier else "proveedor"
        if days < 0:
            add(f"payable:{order.id}:overdue", "payable_overdue", "Pago a proveedor vencido",
                f"{folio} · {supplier}: {amount} vencido desde el {due.strftime('%d/%m/%Y')}",
                f"/panel/ordenes-compra/{order.id}")
        else:
            when = "hoy" if days == 0 else "mañana" if days == 1 else f"el {due.strftime('%d/%m/%Y')}"
            add(f"payable:{order.id}:due", "payable_due_soon", "Pago a proveedor por vencer",
                f"{folio} · {supplier}: {amount} vence {when}", f"/panel/ordenes-compra/{order.id}")

    # Si la orden ya se pagó (o se canceló), sus avisos pendientes dejan de serlo.
    stale = db.query(Notification).filter(
        Notification.tenant_id == user.tenant_id,
        Notification.user_id == user.id,
        Notification.is_read.is_(False),
        Notification.notification_type.in_(["payable_due_soon", "payable_overdue"]),
    ).all()
    for item in stale:
        if item.event_key.split(":")[1] not in payable_ids:
            item.is_read = True


def add_stock_notifications(db: Session, user: User, add) -> None:
    """Productos activos en su existencia mínima o por debajo.

    La clave incluye la última entrada del producto: si se reabastece y vuelve
    a bajar, se avisa de nuevo; mientras siga bajo, no se repite.
    """
    from app.models.inventory import InventoryMovement
    from app.models.product import Product
    from app.services.access_control import get_user_permission_codes

    if "inventory.view" not in get_user_permission_codes(user):
        return
    low = db.query(Product).filter(
        Product.tenant_id == user.tenant_id,
        Product.item_type == "product",
        Product.status == "active",
        Product.min_stock > 0,
        Product.stock_quantity <= Product.min_stock,
    ).all()
    for product in low:
        last_entry = db.query(InventoryMovement.id).filter(
            InventoryMovement.product_id == product.id, InventoryMovement.quantity > 0,
        ).order_by(InventoryMovement.created_at.desc()).first()
        marker = last_entry[0] if last_entry else "none"
        add(f"stock:{product.id}:low:{marker}", "stock_low", "Existencia baja",
            f"{product.name}: quedan {product.stock_quantity.normalize():f} (mínimo {product.min_stock.normalize():f})",
            f"/panel/inventario?producto={product.id}")


def add_delivery_notifications(db: Session, user: User, add) -> None:
    """Entregas abiertas del usuario programadas para hoy o mañana, o atrasadas."""
    from app.models.delivery import Delivery
    from app.services import payables

    today = payables.local_today()
    deliveries = db.query(Delivery).filter(
        Delivery.tenant_id == user.tenant_id,
        Delivery.owner_user_id == user.id,
        Delivery.status.in_(["scheduled", "in_transit"]),
        Delivery.scheduled_date <= today + timedelta(days=1),
    ).all()
    for item in deliveries:
        folio = f"{item.prefix or 'ENT'}-{item.created_at.year}-{item.sequence:04d}"
        days = (item.scheduled_date - today).days
        if days < 0:
            key, kind, title = "late", "delivery_late", "Entrega atrasada"
            when = f"estaba programada el {item.scheduled_date.strftime('%d/%m/%Y')}"
        else:
            key, kind, title = "soon", "delivery_upcoming", "Entrega próxima"
            when = "es hoy" if days == 0 else "es mañana"
        add(f"delivery:{item.id}:{key}:{item.scheduled_date.isoformat()}", kind, title,
            f"{folio} · {item.client.company_name}: {when}", f"/panel/entregas/{item.id}")


def add_receivable_notifications(db: Session, user: User, add) -> None:
    """Cobros a clientes que vencen en los próximos días o ya vencieron.

    Los recibe quien registra cobros (todas las ventas) y el vendedor de cada
    venta (solo las suyas). Al cobrarse por completo, sus avisos se dan por leídos.
    """
    from app.api.v1.collections import collection
    from app.services import payables, receivables
    from app.services.access_control import get_user_permission_codes

    codes = set(get_user_permission_codes(user))
    if "collections.view" not in codes:
        return
    sees_all = "collections.create" in codes
    query = db.query(Quote).filter(Quote.tenant_id == user.tenant_id, Quote.status == "accepted")
    if not sees_all:
        query = query.filter(Quote.owner_user_id == user.id)
    quotes = query.all()
    ids = [q.id for q in quotes]
    by_quote = receivables.payments_by_quote(db, user.tenant_id, ids)
    firsts = receivables.first_deliveries(db, user.tenant_id, ids)
    today = payables.local_today()
    open_ids = set()
    for quote in quotes:
        state = collection(quote, by_quote[quote.id], firsts.get(quote.id), today)
        if state.balance <= 0 or state.days_to_due is None:
            continue
        open_ids.add(str(quote.id))
        if state.days_to_due > PAYABLE_NOTICE_DAYS:
            continue
        amount = f"${state.balance:,.2f} {quote.currency}"
        route = f"/panel/cotizaciones/{quote.id}"
        if state.days_to_due < 0:
            add(f"receivable:{quote.id}:overdue", "receivable_overdue", "Cobro vencido",
                f"{state.quote_folio} · {state.client_name}: {amount} vencido desde el {state.due_date.strftime('%d/%m/%Y')}", route)
        else:
            when = "hoy" if state.days_to_due == 0 else "mañana" if state.days_to_due == 1 else f"el {state.due_date.strftime('%d/%m/%Y')}"
            add(f"receivable:{quote.id}:due", "receivable_due_soon", "Cobro por vencer",
                f"{state.quote_folio} · {state.client_name}: {amount} vence {when}", route)

    stale = db.query(Notification).filter(
        Notification.tenant_id == user.tenant_id,
        Notification.user_id == user.id,
        Notification.is_read.is_(False),
        Notification.notification_type.in_(["receivable_due_soon", "receivable_overdue"]),
    ).all()
    for item in stale:
        if item.event_key.split(":")[1] not in open_ids:
            item.is_read = True


def add_contract_notifications(db: Session, user: User, add) -> None:
    """RF-058: contratos del usuario que entran en su periodo de aviso de
    renovación (un aviso por contrato y fecha de fin) y tickets suyos vencidos."""
    from app.models.crm_service import Contract, Renewal, Ticket
    from app.services import payables

    today = payables.local_today()
    contracts = db.query(Contract).filter(
        Contract.tenant_id == user.tenant_id,
        Contract.owner_user_id == user.id,
        Contract.status == "active",
    ).all()
    for contract in contracts:
        days = (contract.end_date - today).days
        if days > contract.renewal_notice_days:
            continue
        if db.query(Renewal.id).filter(Renewal.contract_id == contract.id).first():
            continue
        folio = f"{contract.prefix or 'CTR'}-{contract.start_date.year}-{contract.sequence:04d}"
        when = "venció" if days < 0 else ("vence hoy" if days == 0 else f"vence en {days} días")
        add(f"contract:{contract.id}:renewal:{contract.end_date.isoformat()}", "contract_expiring",
            "Contrato por renovar", f"{folio} · {contract.client.company_name}: {when}",
            f"/panel/contratos/{contract.id}")

    overdue = db.query(Ticket).filter(
        Ticket.tenant_id == user.tenant_id,
        Ticket.assignee_user_id == user.id,
        Ticket.status.in_(["open", "in_progress"]),
        Ticket.due_date < today,
    ).all()
    for ticket in overdue:
        folio = f"{ticket.prefix or 'TCK'}-{ticket.created_at.year}-{ticket.sequence:04d}"
        add(f"ticket:{ticket.id}:overdue:{ticket.due_date.isoformat()}", "ticket_overdue", "Ticket vencido",
            f"{folio} · {ticket.client.company_name}: {ticket.title}", f"/panel/tickets/{ticket.id}")


# ---------------------------------------------------------------------------
# Avisos inmediatos por asignación de actividades
# ---------------------------------------------------------------------------

def opportunity_route(opportunity_id) -> str:
    """Tablero de oportunidades enfocado en una: se desplaza a ella y la resalta."""
    return f"/panel/oportunidades?oportunidad={opportunity_id}"


def activity_route(activity_id) -> str:
    """Lista de actividades enfocada en una: la página se desplaza a ella y la resalta."""
    return f"/panel/actividades?actividad={activity_id}"


def _actor_name(user: User) -> str:
    return (user.full_name or "").strip() or user.email


def _activity_label(activity: Activity) -> str:
    client = activity.subject_name
    return f"{activity.title} · {client}" if client else activity.title


def _event_notification(db: Session, activity: Activity, user_id, kind: str, title: str, message: str,
                        event_key: str) -> Notification:
    """Notificación de un hecho puntual: cada evento tiene su propia clave única."""
    item = Notification(tenant_id=activity.tenant_id, user_id=user_id, event_key=event_key[:180],
        notification_type=kind, title=title[:160], message=message[:300], route=activity_route(activity.id),
        is_read=False)
    db.add(item)
    return item


def notify_activity_assignment(db: Session, actor: User, activity: Activity, previous_owner_id=None,
                               changed: bool = True) -> set:
    """Crea los avisos por asignar, reasignar o modificar una actividad.

    - Nuevo responsable (al crear o reasignar): "Nueva actividad asignada".
    - Responsable anterior (al reasignar): "Se te retiró una actividad".
    - Mismo responsable y la actividad cambió: "Actividad actualizada".

    Nunca se avisa a quien hizo el cambio. No confirma la transacción; devuelve
    los ids de usuario que recibieron aviso para enviarles Web Push.
    """
    stamp = uuid.uuid4().hex
    actor_name = _actor_name(actor)
    label = _activity_label(activity)
    owner_id = activity.owner_user_id
    recipients = set()

    if previous_owner_id is None or previous_owner_id != owner_id:
        if owner_id != actor.id:
            _event_notification(db, activity, owner_id, "activity_assigned",
                "Nueva actividad asignada", f"{actor_name} te asignó: {label}",
                f"activity:{activity.id}:assigned:{stamp}")
            recipients.add(owner_id)
        if previous_owner_id is not None and previous_owner_id != actor.id:
            new_owner = db.query(User).filter(User.id == owner_id).first()
            new_owner_name = _actor_name(new_owner) if new_owner else "otro usuario"
            _event_notification(db, activity, previous_owner_id, "activity_unassigned",
                "Se te retiró una actividad", f"{actor_name} se la asignó a {new_owner_name}: {label}",
                f"activity:{activity.id}:unassigned:{stamp}")
            recipients.add(previous_owner_id)
    elif changed and owner_id != actor.id:
        _event_notification(db, activity, owner_id, "activity_updated",
            "Actividad actualizada", f"{actor_name} modificó: {label}",
            f"activity:{activity.id}:updated:{stamp}")
        recipients.add(owner_id)
    return recipients
