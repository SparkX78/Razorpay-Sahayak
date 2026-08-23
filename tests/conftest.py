import os

# Tests never use a real merchant secret, even if a developer has a populated .env file.
os.environ["RAZORPAY_WEBHOOK_SECRET"] = "test-webhook-secret"
os.environ["RAZORPAY_KEY_ID"] = "rzp_test_example"
os.environ["RAZORPAY_KEY_SECRET"] = "test-key-secret"

from app.config import get_settings
get_settings.cache_clear()
