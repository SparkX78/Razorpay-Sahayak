from decimal import Decimal
from fastapi.testclient import TestClient
from app.main import app
import app.routes as routes


def test_order_creation_returns_public_checkout_data(monkeypatch):
    monkeypatch.setattr(routes, "create_order", lambda *args: {"id": "order_test_123", "amount": 1250, "currency": "INR", "receipt": "demo-1"})
    with TestClient(app) as client:
        response = client.post("/payments/orders", json={"amount_inr": "12.50", "receipt": "demo-1"})
    assert response.status_code == 201
    assert response.json() == {"order_id": "order_test_123", "amount": 1250, "currency": "INR", "receipt": "demo-1", "key_id": "rzp_test_example"}


def test_order_amount_must_be_positive():
    with TestClient(app) as client:
        response = client.post("/payments/orders", json={"amount_inr": 0})
    assert response.status_code == 422
