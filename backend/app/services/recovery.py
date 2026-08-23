from decimal import Decimal
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.models import AIRecoveryDecision, Customer, PaymentFailure, RecoveryAction, Subscription
from app.services.retry_engine import calculate_optimal_retry
from app.services.ai.recovery_agent import apply_guardrail, recommend
from app.services.voice_agent import queue_supportive_call


def mapping_or_empty(value: object) -> dict:
    """Webhook fields are optional and may be null/lists for some Razorpay methods."""
    return value if isinstance(value, dict) else {}


def text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def paise_to_inr(value: object) -> Decimal:
    try:
        return Decimal(str(value if value is not None else 0)) / Decimal("100")
    except Exception:
        return Decimal("0")


def process_failure(db: Session, payload: dict) -> RecoveryAction:
    """Persist the payment failure and its recovery action before any work is scheduled."""
    envelope = mapping_or_empty(payload.get("payload"))
    payment_container = mapping_or_empty(envelope.get("payment"))
    payment = mapping_or_empty(payment_container.get("entity"))
    subscription_container = mapping_or_empty(envelope.get("subscription"))
    subscription_data = mapping_or_empty(subscription_container.get("entity"))
    payment_id = text_or_none(payment.get("id"))
    if not payment_id:
        raise ValueError("payment.failed payload does not contain payment.entity.id")
    subscription_id = text_or_none(subscription_data.get("id")) or text_or_none(payment.get("subscription_id")) or f"payment:{payment_id}"
    subscription = db.get(Subscription, subscription_id)
    if subscription is None:
        notes = mapping_or_empty(payment.get("notes"))
        customer = Customer(name=text_or_none(notes.get("customer_name")), phone=text_or_none(payment.get("contact")))
        db.add(customer)
        db.flush()
        subscription = Subscription(id=subscription_id, customer_id=customer.id, status="failed", amount=paise_to_inr(payment.get("amount")))
        db.add(subscription)
    else:
        customer = subscription.customer
    error_code = text_or_none(payment.get("error_code"))
    # Set this explicitly because the retry decision is made before SQLAlchemy flushes DB defaults.
    failure = PaymentFailure(
        subscription_id=subscription.id, payment_id=payment_id, order_id=text_or_none(payment.get("order_id")),
        error_code=error_code, error_description=text_or_none(payment.get("error_description")),
        error_source=text_or_none(payment.get("error_source")), error_step=text_or_none(payment.get("error_step")),
        error_reason=text_or_none(payment.get("error_reason")), retry_count=0, status="pending",
    )
    db.add(failure)
    db.flush()
    previous_failures = max((db.scalar(select(func.count(PaymentFailure.id)).where(PaymentFailure.subscription_id == subscription.id)) or 1) - 1, 0)
    previous_actions = db.scalar(select(func.count(RecoveryAction.id)).where(RecoveryAction.payment_id == payment_id)) or 0
    context = {
        "payment_id": payment_id, "order_id": failure.order_id, "amount_inr": str(subscription.amount),
        "currency": text_or_none(payment.get("currency")), "payment_method": text_or_none(payment.get("method")),
        "payment_method_subtype": text_or_none(payment.get("wallet")) or text_or_none(payment.get("bank")),
        "error_code": error_code, "error_description": failure.error_description, "error_source": failure.error_source,
        "error_step": failure.error_step, "error_reason": failure.error_reason, "retry_count": failure.retry_count,
        "previous_failed_attempts": previous_failures, "previous_recovery_actions": previous_actions,
        "customer_id": customer.id if customer else None, "time_of_failure": text_or_none(payment.get("created_at")),
        "risk_indicators": text_or_none(payment.get("risk")),
    }
    recommendation, source, model_name = recommend(context)
    guarded_action, guardrail_decision, guardrail_reason = apply_guardrail(recommendation, error_code)
    if guarded_action in {"customer_action", "alternative_payment_method"}:
        failure.status = "escalate"
        queue_supportive_call(db, customer)
    elif guarded_action == "retry":
        failure.next_retry = calculate_optimal_retry(error_code, failure.retry_count)
    else:
        failure.status = "blocked"
    action_type = "customer_action" if guarded_action == "alternative_payment_method" else "review" if guarded_action == "manual_review" else guarded_action
    action_status = "scheduled" if action_type == "retry" else "pending_customer" if action_type == "customer_action" else "manual_review"
    action = RecoveryAction(
        payment_id=payment_id,
        failure_id=failure.id,
        action_type=action_type,
        reason=(error_code or "UNKNOWN").upper(),
        attempt_number=failure.retry_count,
        scheduled_at=failure.next_retry,
        status=action_status,
    )
    db.add(action)
    db.flush()
    db.add(AIRecoveryDecision(
        payment_id=payment_id, action_id=action.id, model_name=model_name,
        recommended_action=recommendation.recommended_action, recovery_probability=Decimal(str(recommendation.recovery_probability)),
        confidence=Decimal(str(recommendation.confidence)),
        expected_recovery_value=(subscription.amount * Decimal(str(recommendation.recovery_probability))).quantize(Decimal("0.01")),
        priority=recommendation.priority, reason=recommendation.reason, customer_message=recommendation.customer_message,
        recommended_delay_seconds=recommendation.recommended_delay_seconds, guardrail_decision=guardrail_decision,
        guardrail_reason=guardrail_reason, decision_source=source,
    ))
    return action
