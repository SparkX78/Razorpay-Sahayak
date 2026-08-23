from decimal import Decimal
from app.config import get_settings
from app.policies.recovery_policy import decide
from app.services.ai.groq_provider import GroqProvider
from app.services.ai.provider import AIProvider, AIProviderUnavailable
from app.services.ai.schemas import AIRecommendation


def fallback_recommendation(context: dict) -> AIRecommendation:
    decision = decide(context.get("error_code"), context.get("retry_count", 0))
    mapping = {"retry": "retry", "customer_action": "customer_action", "review": "manual_review"}
    action = mapping[decision.action_type]
    probability = 0.60 if action == "retry" else 0.35 if action == "customer_action" else 0.05
    return AIRecommendation(recommended_action=action, recovery_probability=probability, confidence=0.70,
                            priority="medium", reason="AI provider unavailable; deterministic safety policy selected this action.",
                            customer_message="We could not complete your payment. Please review your payment method and try again.",
                            recommended_delay_seconds=3600 if action == "retry" else None)


def recommend(context: dict, provider: AIProvider | None = None) -> tuple[AIRecommendation, str, str]:
    try:
        return (provider or GroqProvider()).recommend(context), "ai", get_settings().ai_model
    except AIProviderUnavailable:
        return fallback_recommendation(context), "fallback_policy", "deterministic-policy"


def apply_guardrail(recommendation: AIRecommendation, error_code: str | None) -> tuple[str, str, str]:
    code = (error_code or "").upper()
    if any(token in code for token in ("FRAUD", "SECURITY", "BLOCKED")):
        return "manual_review", "blocked", "Security/fraud signal requires manual review."
    if recommendation.confidence < get_settings().ai_confidence_threshold:
        return "manual_review", "manual_review", "AI confidence is below the configured threshold."
    if recommendation.recommended_action in {"do_not_retry", "manual_review"}:
        return "manual_review", "approved", "AI recommendation is non-charging and safe."
    return recommendation.recommended_action, "approved", "Recommendation is allowed; execution remains controlled."
