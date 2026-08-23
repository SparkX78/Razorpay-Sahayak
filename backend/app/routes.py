import hashlib
import hmac
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import AIRecoveryDecision, PaymentFailure, RecoveryAction, RecoveryOutcome, Subscription, WebhookEvent, utcnow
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


def ai_view(decision: AIRecoveryDecision) -> dict:
    return {"payment_id": decision.payment_id, "recommended_action": decision.recommended_action,
            "recovery_probability": float(decision.recovery_probability), "confidence": float(decision.confidence),
            "expected_recovery_value": float(decision.expected_recovery_value), "priority": decision.priority,
            "reason": decision.reason, "customer_message": decision.customer_message,
            "recommended_delay_seconds": decision.recommended_delay_seconds, "guardrail_decision": decision.guardrail_decision,
            "guardrail_reason": decision.guardrail_reason, "decision_source": decision.decision_source,
            "model_name": decision.model_name, "created_at": decision.created_at}


class OutcomeRequest(BaseModel):
    outcome: str = Field(pattern="^(recovered|not_recovered|customer_completed|retry_failed|expired|blocked|unknown|pending)$")
    recovered_amount: float | None = Field(default=None, ge=0)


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


@router.get("/payments/{payment_id}/ai-recovery")
def ai_payment_recovery(payment_id: str, db: Session = Depends(get_db)):
    decision = db.scalars(select(AIRecoveryDecision).where(AIRecoveryDecision.payment_id == payment_id).order_by(AIRecoveryDecision.created_at.desc())).first()
    if decision is None:
        raise HTTPException(status_code=404, detail="No AI recovery decision found for this payment")
    return ai_view(decision)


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


@router.post("/recovery/{action_id}/outcome")
def record_outcome(action_id: str, request_data: OutcomeRequest, db: Session = Depends(get_db)):
    action = db.get(RecoveryAction, action_id)
    if action is None:
        raise HTTPException(status_code=404, detail="Recovery action not found")
    outcome = RecoveryOutcome(payment_id=action.payment_id, action_id=action.id, outcome=request_data.outcome,
                              recovered_amount=request_data.recovered_amount, resolved_at=utcnow() if request_data.outcome not in {"pending", "unknown"} else None)
    db.add(outcome)
    db.commit()
    return {"id": outcome.id, "payment_id": outcome.payment_id, "outcome": outcome.outcome, "recovered_amount": outcome.recovered_amount}


@router.get("/ai/recovery/metrics")
def ai_recovery_metrics(db: Session = Depends(get_db)):
    decisions = db.scalars(select(AIRecoveryDecision)).all()
    failures = db.execute(select(PaymentFailure, Subscription).join(Subscription, PaymentFailure.subscription_id == Subscription.id)).all()
    outcomes = db.scalars(select(RecoveryOutcome)).all()
    recovered = [item for item in outcomes if item.outcome in {"recovered", "customer_completed"}]
    failed_value = sum(float(subscription.amount) for _, subscription in failures)
    recovered_value = sum(float(item.recovered_amount or 0) for item in recovered)
    return {"total_failed_payments": len(failures), "ai_analyzed_payments": sum(d.decision_source == "ai" for d in decisions),
            "ai_fallback_decisions": sum(d.decision_source == "fallback_policy" for d in decisions),
            "retry_recommendations": sum(d.recommended_action == "retry" for d in decisions),
            "customer_action_recommendations": sum(d.recommended_action in {"customer_action", "alternative_payment_method"} for d in decisions),
            "blocked_recommendations": sum(d.recommended_action == "do_not_retry" for d in decisions),
            "manual_review_decisions": sum(d.guardrail_decision == "manual_review" for d in decisions),
            "total_failed_payment_value": failed_value, "expected_recoverable_revenue": sum(float(d.expected_recovery_value) for d in decisions),
            "recovered_revenue": recovered_value, "recovery_rate": (len(recovered) / len(failures)) if failures else None,
            "revenue_recovery_rate": (recovered_value / failed_value) if failed_value else None, "pending_outcomes": sum(o.outcome in {"pending", "unknown"} for o in outcomes)}


@router.get("/health")
def healthcheck():
    return {"status": "ok"}
