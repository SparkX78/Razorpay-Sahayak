# Architecture

## Test Mode lifecycle

1. Checkout calls `POST /payments/orders` with an INR amount.
2. The Razorpay service converts it to paise and creates an Order using server-only Test credentials.
3. Razorpay Checkout completes or fails the test transaction.
4. Razorpay sends `payment.failed` through the public HTTPS webhook endpoint.
5. The API verifies `X-Razorpay-Signature` over the raw request body before JSON parsing.
6. `X-Razorpay-Event-Id` is persisted under a unique constraint. A duplicate stops with a 2xx response.
7. A payment failure and `RecoveryAction` are saved in the same transaction.
8. Recovery APIs expose the stored action.

## Deterministic policy

| Failure category | Action |
| --- | --- |
| Gateway/network/bank decline | Schedule a bounded retry in the permitted IST window. |
| Expired mandate/card or insufficient funds | Request customer action. |
| Fraud/security-related error | Block automatic recovery and require review. |

The retry endpoint records a request only; real payment retry requires an approved provider flow and customer consent. Production should use a durable queue and Alembic migrations instead of in-process execution and `create_all`.
