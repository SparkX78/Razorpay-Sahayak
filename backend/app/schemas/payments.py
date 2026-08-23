from decimal import Decimal
from pydantic import BaseModel, Field


class OrderCreate(BaseModel):
    amount_inr: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    currency: str = Field(default="INR", pattern="^[A-Z]{3}$")
    receipt: str | None = Field(default=None, max_length=40)
    notes: dict[str, str] = Field(default_factory=dict)


class OrderResponse(BaseModel):
    order_id: str
    amount: int
    currency: str
    receipt: str | None
    key_id: str
