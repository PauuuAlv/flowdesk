import hashlib
import hmac
import unittest
from unittest.mock import patch

from app.core.config import settings
from app.services.mercado_pago import create_order, validate_webhook_signature


class MercadoPagoOrderTests(unittest.TestCase):
    def setUp(self):
        self.previous_webhook_url = settings.MERCADO_PAGO_WEBHOOK_URL
        self.previous_frontend_url = settings.FRONTEND_URL
        settings.MERCADO_PAGO_WEBHOOK_URL = "https://api.example.com/webhook"
        settings.FRONTEND_URL = "https://app.example.com"

    def tearDown(self):
        settings.MERCADO_PAGO_WEBHOOK_URL = self.previous_webhook_url
        settings.FRONTEND_URL = self.previous_frontend_url

    @patch("app.services.mercado_pago._request")
    def test_create_order_uses_orders_api_and_decimal_amounts(self, request_mock):
        request_mock.return_value = {
            "id": "ORDTST123",
            "checkout_url": "https://mercadopago.example/checkout/ORDTST123",
        }

        order = create_order(
            payment_id="3d17ae4e-100f-4a84-981b-123456789abc",
            plan_name="Pro",
            billing_cycle="monthly",
            amount_cents=249900,
        )

        self.assertEqual(order.id, "ORDTST123")
        method, path = request_mock.call_args.args
        payload = request_mock.call_args.kwargs["payload"]
        self.assertEqual((method, path), ("POST", "/v1/orders"))
        self.assertEqual(payload["type"], "online")
        self.assertEqual(payload["processing_mode"], "manual")
        self.assertEqual(payload["capture_mode"], "automatic")
        self.assertEqual(payload["total_amount"], "2499.00")
        self.assertEqual(payload["external_reference"], "3d17ae4e100f4a84981b123456789abc")
        self.assertEqual(payload["items"][0]["unit_price"], "2499.00")
        self.assertNotIn("external_code", payload["items"][0])
        self.assertNotIn("payer", payload)
        self.assertEqual(payload["config"]["online"]["auto_return"], "approved")
        self.assertIn("/panel/configuracion/plan/resultado?pago=aprobado", payload["config"]["online"]["success_url"])
        self.assertIn("referencia=3d17ae4e-100f-4a84-981b-123456789abc", payload["config"]["online"]["success_url"])
        self.assertIn("pago=pendiente", payload["config"]["online"]["pending_url"])
        self.assertIn("pago=rechazado", payload["config"]["online"]["failure_url"])
        self.assertTrue(request_mock.call_args.kwargs["idempotency_key"])

    def test_webhook_signature_matches_mercado_pago_manifest(self):
        previous_secret = settings.MERCADO_PAGO_WEBHOOK_SECRET
        settings.MERCADO_PAGO_WEBHOOK_SECRET = "test-secret"
        try:
            data_id = "ORDTST123"
            request_id = "request-456"
            timestamp = "1742505638683"
            manifest = f"id:{data_id.lower()};request-id:{request_id};ts:{timestamp};"
            digest = hmac.new(b"test-secret", manifest.encode(), hashlib.sha256).hexdigest()
            signature = f"ts={timestamp},v1={digest}"

            self.assertTrue(validate_webhook_signature(
                signature=signature,
                request_id=request_id,
                data_id=data_id,
            ))
        finally:
            settings.MERCADO_PAGO_WEBHOOK_SECRET = previous_secret


if __name__ == "__main__":
    unittest.main()
