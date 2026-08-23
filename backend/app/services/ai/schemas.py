from typing import Literal
from pydantic import BaseModel, Field

AllowedAction = Literal["retry", "customer_action", "alternative_payment_method", "do_not_retry", "manual_review"]


class AIRecommendation(BaseModel):
    recommended_action: AllowedAction
    recovery_probability: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    priority: Literal["low", "medium", "high"]
    reason: str = Field(min_length=1, max_length=500)
    customer_message: str = Field(min_length=1, max_length=500)
    recommended_delay_seconds: int | None = Field(default=None, ge=0, le=604800)

