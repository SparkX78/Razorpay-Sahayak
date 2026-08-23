from typing import Protocol
from app.services.ai.schemas import AIRecommendation


class AIProviderUnavailable(RuntimeError):
    pass


class AIProvider(Protocol):
    def recommend(self, context: dict) -> AIRecommendation: ...
