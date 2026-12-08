import hashlib
import hmac
import json
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from decimal import Decimal

from app.core.config import settings


class MercadoPagoError(RuntimeError):
    pass


@dataclass(frozen=True)
class MercadoPagoOrder:
    id: str
    checkout_url: str


def _request(method: str, path: str, *, payload: dict | None = None, idempotency_key: str | None = None) -> dict:
    if not settings.MERCADO_PAGO_ACCESS_TOKEN:
        raise MercadoPagoError("Mercado Pago is not configured")
    headers = {
        "Authorization": f"Bearer {settings.MERCADO_PAGO_ACCESS_TOKEN}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if idempotency_key:
        headers["X-Idempotency-Key"] = idempotency_key
    request = urllib.request.Request(
        f"{settings.MERCADO_PAGO_API_URL.rstrip('/')}{path}",
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        detail = exc.read().decode("utf-8", errors="replace") if isinstance(exc, urllib.error.HTTPError) else str(exc)
        raise MercadoPagoError(f"Mercado Pago request failed: {detail[:500]}") from exc


def create_order(*, payment_id: str, plan_name: str, billing_cycle: str, amount_cents: int) -> MercadoPagoOrder:
    if not settings.MERCADO_PAGO_WEBHOOK_URL:
        raise MercadoPagoError("Mercado Pago webhook URL is not configured")
    cycle = "anual" if billing_cycle == "annual" else "mensual"
    amount = f"{Decimal(amount_cents) / Decimal(100):.2f}"
    external_reference = payment_id.replace("-", "")
    payload = {
        "type": "online",
        "processing_mode": "manual",
        "capture_mode": "automatic",
        "total_amount": amount,
        "external_reference": external_reference,
        "description": f"Flowdesk {plan_name} - suscripción {cycle}",
        "items": [{
            "title": f"Flowdesk {plan_name} - suscripción {cycle}",
            "quantity": 1,
            "unit_price": amount,
        }],
        "config": {
            "statement_descriptor": "FLOWDESK",
            "online": {
                "success_url": f"{settings.FRONTEND_URL}/panel/configuracion/plan/resultado?pago=aprobado&referencia={payment_id}",
                "pending_url": f"{settings.FRONTEND_URL}/panel/configuracion/plan/resultado?pago=pendiente&referencia={payment_id}",
                "failure_url": f"{settings.FRONTEND_URL}/panel/configuracion/plan/resultado?pago=rechazado&referencia={payment_id}",
                "auto_return": "approved",
            },
        },
    }
    result = _request("POST", "/v1/orders", payload=payload, idempotency_key=str(uuid.uuid4()))
    checkout_url = result.get("checkout_url")
    if not result.get("id") or not checkout_url:
        raise MercadoPagoError("Mercado Pago returned an incomplete order")
    return MercadoPagoOrder(id=str(result["id"]), checkout_url=str(checkout_url))


def get_order(order_id: str) -> dict:
    return _request("GET", f"/v1/orders/{order_id}")


def validate_webhook_signature(*, signature: str | None, request_id: str | None, data_id: str | None) -> bool:
    secret = settings.MERCADO_PAGO_WEBHOOK_SECRET
    if not secret or not signature or not request_id or not data_id:
        return False
    parts = dict(part.split("=", 1) for part in signature.split(",") if "=" in part)
    timestamp, received = parts.get("ts"), parts.get("v1")
    if not timestamp or not received:
        return False
    normalized_data_id = str(data_id).lower()
    manifest = f"id:{normalized_data_id};request-id:{request_id};ts:{timestamp};"
    expected = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, received)
