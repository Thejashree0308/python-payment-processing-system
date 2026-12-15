from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.models.transaction import TransactionEventType, TransactionStatus

SUPPORTED_CURRENCIES = frozenset({"AUD", "CAD", "EUR", "GBP", "INR", "JPY", "USD"})


class TransactionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: Annotated[str, Field(min_length=1, max_length=100)]
    customer_email: EmailStr
    amount: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    simulate_failure: bool = False
    simulate_pending: bool = False

    @model_validator(mode="after")
    def validate_simulated_outcome(self) -> "TransactionCreate":
        if self.simulate_failure and self.simulate_pending:
            raise ValueError("A payment cannot simulate failure and pending at once.")
        return self

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        if value not in SUPPORTED_CURRENCIES:
            raise ValueError("Currency is not supported by this simulator.")
        return value


class TransactionProcess(BaseModel):
    model_config = ConfigDict(extra="forbid")

    simulate_failure: bool = False


class RefundCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: Annotated[
        Decimal | None,
        Field(default=None, gt=0, max_digits=12, decimal_places=2),
    ]


class TransactionEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: TransactionEventType
    amount: Decimal | None
    details: str
    created_at: datetime


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    customer_id: str
    customer_email: EmailStr
    amount: Decimal
    refunded_amount: Decimal
    currency: str
    status: TransactionStatus
    created_at: datetime
    updated_at: datetime
    history: list[TransactionEventResponse]
