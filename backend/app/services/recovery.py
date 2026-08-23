from decimal import Decimal
from sqlalchemy.orm import Session
from app.models import Customer, PaymentFailure, RecoveryAction, Subscription
from app.policies.recovery_policy import decide
from app.services.retry_engine import calculate_optimal_retry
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
    notes = mapping_or_empty(payment.get("notes"))
    customer = Customer(name=text_or_none(notes.get("customer_name")), phone=text_or_none(payment.get("contact")))
    db.add(customer)
    db.flush()
    subscription = db.get(Subscription, subscription_id)
    if subscription is None:
        subscription = Subscription(id=subscription_id, customer_id=customer.id, status="failed", amount=paise_to_inr(payment.get("amount")))
        db.add(subscription)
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
    decision = decide(error_code, failure.retry_count)
    if decision.action_type == "customer_action":
        failure.status = "escalate"
        queue_supportive_call(db, customer)
    elif decision.action_type == "retry":
        failure.next_retry = calculate_optimal_retry(error_code, failure.retry_count)
    else:
        failure.status = "blocked"
    action = RecoveryAction(
        payment_id=payment_id,
        failure_id=failure.id,
        action_type=decision.action_type,
        reason=(error_code or "UNKNOWN").upper(),
        attempt_number=failure.retry_count,
        scheduled_at=failure.next_retry,
        status=decision.status,
    )
    db.add(action)
    return action
