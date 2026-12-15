import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.ticket_settings import Money


class PurchaseRequest(BaseModel):
    quantity: Annotated[int, Field(strict=True, ge=1, le=10)]


class Total(BaseModel):
    amount: int
    currency: Literal["RUB"] = "RUB"


class IssuedTicket(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    code: str
    price: Money
    purchased_at: datetime


class Purchase(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    status: str
    quantity: int
    total: Total
    expires_at: datetime
    created_at: datetime
    confirmation_url: str | None = None
    tickets: list[IssuedTicket] | None = None
