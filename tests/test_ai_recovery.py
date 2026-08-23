import pytest
from pydantic import ValidationError

from app.services.ai.provider import AIProviderUnavailable
from app.services.ai.recovery_agent import apply_guardrail, recommend
from app.services.ai.schemas import AIRecommendation


class UnavailableProvider:
    def recommend(self, context):
        raise AIProviderUnavailable("offline")


class ValidProvider:
    def recommend(self, context):
        return AIRecommendation(recommended_action="retry", recovery_probability=0.82, confidence=0.91,
                                priority="high", reason="Temporary failure with no prior attempts.",
                                customer_message="Your payment hit a temporary issue. You can safely try again.",
                                recommended_delay_seconds=30)


def test_valid_ai_response_is_used():
    decision, source, model = recommend({"error_code": "NETWORK_ERROR"}, provider=ValidProvider())
    assert decision.recommended_action == "retry"
    assert source == "ai"


@pytest.mark.parametrize("payload", [
    {"recommended_action": "unknown", "recovery_probability": 0.5, "confidence": 0.8, "priority": "low", "reason": "x", "customer_message": "x"},
    {"recommended_action": "retry", "recovery_probability": 1.2, "confidence": 0.8, "priority": "low", "reason": "x", "customer_message": "x"},
])
def test_schema_rejects_unsupported_action_and_invalid_probability(payload):
    with pytest.raises(ValidationError):
        AIRecommendation.model_validate(payload)


def test_low_confidence_is_sent_to_manual_review():
    result = AIRecommendation(recommended_action="retry", recovery_probability=0.8, confidence=0.2, priority="high", reason="x", customer_message="x")
    action, decision, _ = apply_guardrail(result, "NETWORK_ERROR")
    assert (action, decision) == ("manual_review", "manual_review")


def test_security_signal_overrides_ai_recommendation():
    result = ValidProvider().recommend({})
    action, decision, _ = apply_guardrail(result, "FRAUD")
    assert (action, decision) == ("manual_review", "blocked")


def test_provider_failure_is_explicitly_marked_as_fallback():
    decision, source, model = recommend({"error_code": "NETWORK_ERROR", "retry_count": 0}, provider=UnavailableProvider())
    assert source == "fallback_policy"
    assert model == "deterministic-policy"
    assert decision.recommended_action == "retry"


def test_repeated_failure_fallback_stops_blind_retrying():
    decision, _, _ = recommend({"error_code": "NETWORK_ERROR", "retry_count": 4}, provider=UnavailableProvider())
    assert decision.recommended_action == "customer_action"
