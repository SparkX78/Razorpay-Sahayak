from dataclasses import dataclass

TEMPORARY_FAILURES = {"GATEWAY_ERROR", "NETWORK_ERROR", "BAD_REQUEST_PAYMENT_DECLINED_BY_BANK"}
CUSTOMER_ACTION_FAILURES = {"MANDATE_EXPIRED", "INVALID_CARD", "CARD_EXPIRED", "INSUFFICIENT_FUNDS"}
BLOCKED_FAILURES = {"FRAUD", "SUSPECTED_FRAUD", "PAYMENT_BLOCKED"}
MAX_RETRY_ATTEMPTS = 3


@dataclass(frozen=True)
class RecoveryDecision:
    action_type: str
    status: str


def decide(error_code: str | None, attempt_number: int) -> RecoveryDecision:
    code = (error_code or "UNKNOWN").upper()
    if code in BLOCKED_FAILURES:
        return RecoveryDecision("review", "blocked")
    if code in CUSTOMER_ACTION_FAILURES:
        return RecoveryDecision("customer_action", "pending_customer")
    if code in TEMPORARY_FAILURES and attempt_number < MAX_RETRY_ATTEMPTS:
        return RecoveryDecision("retry", "scheduled")
    return RecoveryDecision("customer_action", "pending_customer")
