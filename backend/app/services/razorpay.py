from decimal import Decimal, ROUND_HALF_UP
from app.config import get_settings


class RazorpayConfigurationError(RuntimeError):
    pass


class RazorpayProviderError(RuntimeError):
    pass


def create_order(amount_inr: Decimal, currency: str, receipt: str | None, notes: dict[str, str]) -> dict:
    """Create a genuine Razorpay Test/Live order; credentials are read only from the environment."""
    settings = get_settings()
    if not settings.razorpay_key_id or not settings.razorpay_key_secret:
        raise RazorpayConfigurationError("RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET must be set in .env")
    try:
        import razorpay
        client = razorpay.Client(auth=(settings.razorpay_key_id, settings.razorpay_key_secret))
        amount_paise = int((amount_inr * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        payload = {"amount": amount_paise, "currency": currency, "notes": notes}
        if receipt:
            payload["receipt"] = receipt
        return dict(client.order.create(payload))
    except RazorpayConfigurationError:
        raise
    except Exception as exc:
        raise RazorpayProviderError("Razorpay could not create the order") from exc
