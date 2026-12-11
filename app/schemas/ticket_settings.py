import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool


class Money(BaseModel):
    amount: Annotated[int, Field(strict=True, le=2147483647)]
    currency: Literal["RUB"]


class TicketSettingsRequest(BaseModel):
    price: Money
    quantity: Annotated[int, Field(strict=True, le=2147483647)]
    sales_open: StrictBool


class TicketSettings(TicketSettingsRequest):
    event_id: uuid.UUID
    available: int
