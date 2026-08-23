from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")
TECHNICAL_FAILURES = {"GATEWAY_ERROR", "NETWORK_ERROR", "BAD_REQUEST_PAYMENT_DECLINED_BY_BANK"}


def needs_human_outreach(error_code: str | None) -> bool:
    return (error_code or "").upper() not in TECHNICAL_FAILURES


def calculate_optimal_retry(error_code: str | None, retry_count: int, now: datetime | None = None) -> datetime:
    """Return an exponential-backoff retry time inside the 10:00–20:00 IST window."""
    if retry_count < 0:
        raise ValueError("retry_count cannot be negative")
    base_delays = {"BAD_REQUEST_PAYMENT_DECLINED_BY_BANK": 120, "GATEWAY_ERROR": 60, "NETWORK_ERROR": 30}
    base = base_delays.get((error_code or "").upper(), 180)
    candidate = (now or datetime.now(IST)).astimezone(IST) + timedelta(minutes=base * (2 ** min(retry_count, 4)))
    if candidate.time() < time(10):
        candidate = candidate.replace(hour=10, minute=0, second=0, microsecond=0)
    elif candidate.time() >= time(20):
        candidate = datetime.combine(candidate.date() + timedelta(days=1), time(10), tzinfo=IST)
    return candidate.astimezone(UTC)

