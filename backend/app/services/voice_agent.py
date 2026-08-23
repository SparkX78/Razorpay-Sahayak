import logging
from sqlalchemy.orm import Session
from app.models import Customer, VoiceLog

logger = logging.getLogger(__name__)


def queue_supportive_call(db: Session, customer: Customer, merchant_name: str = "your merchant") -> VoiceLog:
    """Create an auditable mock task; plug Vapi/Retell in only after consent review."""
    log = VoiceLog(customer_id=customer.id, call_status="queued", summary=f"Supportive recovery outreach queued for {merchant_name}; no payment details requested.")
    db.add(log)
    logger.info("Voice outreach queued for customer %s", customer.id)
    return log

