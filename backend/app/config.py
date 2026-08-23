from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "sqlite:///./sahayak.db"
    razorpay_key_id: str | None = None
    razorpay_key_secret: str | None = None
    razorpay_webhook_secret: str | None = None
    groq_api_key: str | None = None
    ai_model: str = "llama-3.3-70b-versatile"
    ai_confidence_threshold: float = 0.65
    app_env: str = "development"
    log_level: str = "INFO"
    enable_live_retries: bool = False
    voice_provider: str = "mock"
    vapi_api_key: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
