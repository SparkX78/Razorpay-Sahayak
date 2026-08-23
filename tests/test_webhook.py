import hashlib
import hmac
import json
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.config import get_settings
from app.database import SessionLocal
from app.main import app
from app.models import Customer, PaymentFailure


def signed_headers(raw: bytes) -> dict[str, str]:
    signature = hmac.new(get_settings().razorpay_webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
    return {"X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": f"event_{uuid4().hex}"}


def test_valid_failed_payment_is_accepted():
    payload = {"event": "payment.failed", "payload": {"payment": {"entity": {"id": f"pay_test_{uuid4().hex}", "amount": 19900, "contact": "+919000000000", "error_code": "NETWORK_ERROR"}}}}
    raw = json.dumps(payload).encode()
    # Sign with the active test/local configuration, including values loaded from .env.
    signature = hmac.new(get_settings().razorpay_webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
    with TestClient(app) as client:
        response = client.post("/webhooks/razorpay", content=raw, headers={"X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": f"event_{uuid4().hex}"})
    assert response.status_code == 202
    assert response.json()["status"] == "accepted"


def test_invalid_signature_is_rejected():
    with TestClient(app) as client:
        response = client.post("/webhooks/razorpay", content=b"{}", headers={"X-Razorpay-Signature": "invalid"})
    assert response.status_code == 401


def test_missing_event_id_is_rejected_after_signature_validation():
    raw = b'{"event":"payment.failed"}'
    signature = hmac.new(get_settings().razorpay_webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
    with TestClient(app) as client:
        response = client.post("/webhooks/razorpay", content=raw, headers={"X-Razorpay-Signature": signature})
    assert response.status_code == 400


def test_duplicate_event_id_is_idempotent():
    event_id = f"event_{uuid4().hex}"
    payload = {"event": "payment.failed", "payload": {"payment": {"entity": {"id": f"pay_test_{uuid4().hex}", "amount": 1000, "error_code": "NETWORK_ERROR"}}}}
    raw = json.dumps(payload).encode()
    signature = hmac.new(get_settings().razorpay_webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
    headers = {"X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": event_id}
    with TestClient(app) as client:
        assert client.post("/webhooks/razorpay", content=raw, headers=headers).status_code == 202
        response = client.post("/webhooks/razorpay", content=raw, headers=headers)
    assert response.json()["status"] == "duplicate"


def test_ai_recovery_endpoint_exposes_explicit_fallback_when_groq_is_unavailable():
    payment_id = f"pay_test_{uuid4().hex}"
    payload = {"event": "payment.failed", "payload": {"payment": {"entity": {"id": payment_id, "amount": 1000, "error_code": "NETWORK_ERROR"}}}}
    raw = json.dumps(payload).encode()
    with TestClient(app) as client:
        accepted = client.post("/webhooks/razorpay", content=raw, headers=signed_headers(raw))
        response = client.get(f"/payments/{payment_id}/ai-recovery")
        metrics = client.get("/ai/recovery/metrics")
    assert accepted.status_code == 202
    assert response.status_code == 200
    assert response.json()["decision_source"] == "fallback_policy"
    assert metrics.status_code == 200


@pytest.mark.parametrize(
    ("notes_present", "notes", "expected_name"),
    [(True, [], None), (True, {}, None), (True, None, None), (False, None, None), (True, {"customer_name": "Rohan"}, "Rohan")],
    ids=["list", "empty-dictionary", "null", "missing", "valid-dictionary"],
)
def test_realistic_optional_notes_shapes_are_safe(notes_present, notes, expected_name):
    payment_id = f"pay_test_{uuid4().hex}"
    contact = f"+919{uuid4().int % 10**9:09d}"
    entity = {
        "id": payment_id, "order_id": f"order_{uuid4().hex}", "amount": 19900, "contact": contact,
        "error_code": "NETWORK_ERROR", "error_description": "Network unavailable", "error_source": "customer",
        "error_step": "payment_authentication", "error_reason": "payment_failed",
    }
    if notes_present:
        entity["notes"] = notes
    raw = json.dumps({"event": "payment.failed", "payload": {"payment": {"entity": entity}}}).encode()
    with TestClient(app) as client:
        response = client.post("/webhooks/razorpay", content=raw, headers=signed_headers(raw))
    assert response.status_code == 202
    db = SessionLocal()
    try:
        failure = db.scalars(select(PaymentFailure).where(PaymentFailure.payment_id == payment_id)).one()
        customer = db.get(Customer, failure.subscription.customer_id)
        assert customer.name == expected_name
        assert customer.phone == contact
        assert failure.order_id == entity["order_id"]
        assert failure.error_code == entity["error_code"]
        assert failure.error_description == entity["error_description"]
        assert failure.error_source == entity["error_source"]
        assert failure.error_step == entity["error_step"]
        assert failure.error_reason == entity["error_reason"]
    finally:
        db.close()
