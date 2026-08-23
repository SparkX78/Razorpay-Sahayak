from datetime import datetime
from zoneinfo import ZoneInfo
import pytest
from app.services.retry_engine import calculate_optimal_retry, needs_human_outreach


def test_retry_is_in_business_window():
    retry = calculate_optimal_retry("NETWORK_ERROR", 0, datetime(2026, 8, 23, 1, 0, tzinfo=ZoneInfo("UTC")))
    assert 10 <= retry.astimezone(ZoneInfo("Asia/Kolkata")).hour < 20


def test_customer_failure_escalates_to_human():
    assert needs_human_outreach("MANDATE_EXPIRED")
    assert not needs_human_outreach("GATEWAY_ERROR")


def test_negative_retry_count_is_rejected():
    with pytest.raises(ValueError):
        calculate_optimal_retry("NETWORK_ERROR", -1)

