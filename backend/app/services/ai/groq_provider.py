import json
import httpx
from app.config import get_settings
from app.services.ai.prompts import SYSTEM_PROMPT
from app.services.ai.provider import AIProviderUnavailable
from app.services.ai.schemas import AIRecommendation


class GroqProvider:
    def recommend(self, context: dict) -> AIRecommendation:
        settings = get_settings()
        if not settings.groq_api_key:
            raise AIProviderUnavailable("GROQ_API_KEY is not configured")
        body = {"model": settings.ai_model, "temperature": 0.1, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                             {"role": "user", "content": "Recovery context (missing fields are unknown):\n" + json.dumps(context)}]}
        try:
            response = httpx.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.groq_api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=15,
            )

            print("GROQ STATUS:", response.status_code)

            if response.status_code >= 400:
                print("GROQ RESPONSE:", response.text)

            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return AIRecommendation.model_validate_json(content)
        except Exception as exc:
            print("========== GROQ ERROR ==========")
            print(type(exc).__name__)
            print(str(exc))
            print("================================")
            raise AIProviderUnavailable(
                "Groq AI provider unavailable or returned invalid structured output"
            ) from exc
