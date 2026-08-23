# Razorpay Sahayak

Razorpay Sahayak is a Test Mode FastAPI portfolio project for recovering failed payments. It combines Razorpay events with a Groq LLM that produces validated recovery recommendations; deterministic guardrails control what can be actioned.

## Implemented flow

`Checkout demo → POST /payments/orders → Razorpay Test Order → failed Test payment → signed webhook → database → RecoveryAction → recovery API`

- Creates genuine Razorpay Orders through the official Python SDK.
- Serves Test Checkout at `/demo/checkout.html`.
- Validates webhook HMAC-SHA256 against the raw request body.
- Uses `X-Razorpay-Event-Id` with a unique database constraint; duplicates get 2xx and create no duplicate action.
- Persists failures/actions: technical errors schedule bounded retries, expired payment details need customer action, and fraud/security errors are blocked from automatic retry.
- The AI receives sanitized payment/failure/recovery history context, returns structured JSON, estimates recovery probability and expected value, and generates a concise customer message.
- If Groq is unavailable, a visible `fallback_policy` decision is persisted; it is never presented as AI output.
- Records a retry request without attempting any unapproved charge.

## VS Code setup

Open this folder in VS Code, then run:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Put only your Razorpay **Test Mode** credentials into `.env`:

```dotenv
RAZORPAY_KEY_ID=rzp_test_...
RAZORPAY_KEY_SECRET=...
RAZORPAY_WEBHOOK_SECRET=the-secret-configured-in-the-Razorpay-webhook
```

Start the app:

```bat
set PYTHONPATH=backend
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` or `http://127.0.0.1:8000/demo/checkout.html`.
The visual AI demo is at `http://127.0.0.1:8000/demo/ai-dashboard.html`.

## Test Mode webhook

1. Start an HTTPS tunnel: `cloudflared tunnel --url http://127.0.0.1:8000`.
2. In Razorpay **Test Mode**, configure `<public-url>/webhooks/razorpay` for `payment.failed`.
3. Set the same webhook secret in `.env`.
4. Create an order in Swagger or the checkout page, then follow Razorpay's documented Test Mode failure flow.
5. Show the result in `GET /payments/{payment_id}/recovery` or `GET /recovery/actions`.

## API

| Endpoint | Purpose |
| --- | --- |
| `POST /payments/orders` | Creates a Razorpay Order from a positive INR amount. |
| `POST /webhooks/razorpay` | Receives signed `payment.failed` events. |
| `GET /payments/{payment_id}/recovery` | Shows recovery actions for one payment. |
| `GET /recovery/actions` | Lists recovery actions. |
| `POST /recovery/{action_id}/retry` | Records an eligible manual retry request. |
| `GET /payments/{payment_id}/ai-recovery` | Shows the structured AI/fallback decision. |
| `GET /ai/recovery/metrics` | Returns observed and expected revenue-recovery metrics. |
| `POST /recovery/{action_id}/outcome` | Records a real outcome; it never fabricates revenue. |
| `GET /health` | Liveness check. |

## Tests

```bat
set PYTHONPATH=backend
pytest tests -q -p no:cacheprovider
```

Tests use fake credentials and mock Order creation; they never call the live Razorpay API.

## GitHub

```bat
git add .
git commit -m "Build Razorpay Test Mode recovery lifecycle"
git remote add origin https://github.com/YOUR-USERNAME/razorpay-sahayak.git
git push -u origin main
```

## Production boundary

Before production, add migrations, encrypted PII, consent/opt-out controls, a durable queue, audit monitoring, rate limits, and compliance review. Never request CVVs, OTPs, UPI PINs, or passwords in recovery interactions.
