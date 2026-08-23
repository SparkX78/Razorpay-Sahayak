from app.policies.recovery_policy import decide


def test_temporary_failure_schedules_bounded_retry():
    assert decide("NETWORK_ERROR", 0).action_type == "retry"
    assert decide("NETWORK_ERROR", 3).action_type == "customer_action"


def test_security_failure_is_never_automatically_retried():
    decision = decide("FRAUD", 0)
    assert decision.action_type == "review"
    assert decision.status == "blocked"
