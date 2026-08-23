import hashlib
import hmac
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import RecoveryAction, WebhookEvent, utcnow
from app.schemas.payments import OrderCreate, OrderResponse
from app.services.razorpay import RazorpayConfigurationError, RazorpayProviderError, create_order
from app.services.recovery import process_failure

router = APIRouter()
SUPPORTED_EVENTS = {"payment.failed"}


def verify_signature(payload: bytes, signature: str | None) -> bool:
    secret = get_settings().razorpay_webhook_secret
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def action_view(action: RecoveryAction) -> dict:
    return {"id": action.id, "payment_id": action.payment_id, "action_type": action.action_type,
            "reason": action.reason, "attempt_number": action.attempt_number, "status": action.status,
            "scheduled_at": action.scheduled_at, "executed_at": action.executed_at, "last_error": action.last_error}


@router.post("/payments/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_payment_order(order: OrderCreate):
    try:
        created = create_order(order.amount_inr, order.currency, order.receipt, order.notes)
    except RazorpayConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RazorpayProviderError as exc:
        raise HTTPException(status_code=502, detail="Razorpay order creation failed") from exc
    return OrderResponse(order_id=created["id"], amount=created["amount"], currency=created["currency"],
                         receipt=created.get("receipt"), key_id=get_settings().razorpay_key_id or "")


@router.post("/webhooks/razorpay", status_code=status.HTTP_202_ACCEPTED)
async def razorpay_webhook(request: Request, x_razorpay_signature: str | None = Header(default=None),
                            x_razorpay_event_id: str | None = Header(default=None), db: Session = Depends(get_db)):
    if not get_settings().razorpay_webhook_secret:
        raise HTTPException(status_code=503, detail="RAZORPAY_WEBHOOK_SECRET is not configured")
    raw = await request.body()
    if not verify_signature(raw, x_razorpay_signature):
        raise HTTPException(status_code=401, detail="Invalid or missing Razorpay signature")
    if not x_razorpay_event_id:
        raise HTTPException(status_code=400, detail="Missing X-Razorpay-Event-Id header")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook JSON payload must be an object")
    event_type = payload.get("event", "")
    if event_type not in SUPPORTED_EVENTS:
        return {"status": "ignored", "event": event_type}
    try:
        db.add(WebhookEvent(event_id=x_razorpay_event_id, event_type=event_type))
        db.flush()
        action = process_failure(db, payload)
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"status": "duplicate", "event_id": x_razorpay_event_id}
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "accepted", "event_id": x_razorpay_event_id, "recovery_action_id": action.id}


@router.get("/payments/{payment_id}/recovery")
def payment_recovery(payment_id: str, db: Session = Depends(get_db)):
    actions = db.scalars(select(RecoveryAction).where(RecoveryAction.payment_id == payment_id).order_by(RecoveryAction.scheduled_at)).all()
    if not actions:
        raise HTTPException(status_code=404, detail="No recovery data found for this payment")
    return {"payment_id": payment_id, "actions": [action_view(action) for action in actions]}


@router.get("/recovery/actions")
def list_recovery_actions(status_filter: str | None = None, db: Session = Depends(get_db)):
    statement = select(RecoveryAction).order_by(RecoveryAction.scheduled_at.desc())
    if status_filter:
        statement = statement.where(RecoveryAction.status == status_filter)
    return {"actions": [action_view(action) for action in db.scalars(statement).all()]}


@router.post("/recovery/{action_id}/retry")
def request_retry(action_id: str, db: Session = Depends(get_db)):
    action = db.get(RecoveryAction, action_id)
    if action is None:
        raise HTTPException(status_code=404, detail="Recovery action not found")
    if action.action_type != "retry" or action.status not in {"scheduled", "failed"}:
        raise HTTPException(status_code=409, detail="This recovery action is not eligible for retry")
    action.status = "manual_retry_requested"
    action.executed_at = utcnow()
    db.commit()
    db.refresh(action)
    return action_view(action)


@router.get("/health")
def healthcheck():
    return {"status": "ok"}
