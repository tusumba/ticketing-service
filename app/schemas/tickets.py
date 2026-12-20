import uuid
from datetime import date

from pydantic import BaseModel

from app.schemas.purchases import IssuedTicket


class TicketEvent(BaseModel):
    id: uuid.UUID
    title: str
    date: date
    place_address: str


class TicketPage(BaseModel):
    items: list[IssuedTicket]
    total: int
    page: int
    size: int


class TicketDetail(IssuedTicket):
    event: TicketEvent | None
