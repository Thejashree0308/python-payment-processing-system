from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status
from redis import Redis
from sqlalchemy.orm import Session

from app.api.dependencies import get_redis, require_api_key
from app.db.session import get_db
from app.schemas.transaction import (
    RefundCreate,
    TransactionCreate,
    TransactionProcess,
    TransactionResponse,
)
from app.services.payment_service import (
    create_transaction,
    get_transaction,
    list_transactions,
    process_pending_transaction,
    refund_transaction,
)

router = APIRouter(
    prefix="/transactions",
    tags=["transactions"],
    dependencies=[Depends(require_api_key)],
)


@router.post(
    "",
    response_model=TransactionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and process a payment",
)
def create_payment(
    request: TransactionCreate,
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=255),
    ],
    db: Session = Depends(get_db),
    redis_client: Redis = Depends(get_redis),
) -> TransactionResponse:
    transaction = create_transaction(db, redis_client, request, idempotency_key)
    return TransactionResponse.model_validate(transaction)


@router.get(
    "",
    response_model=list[TransactionResponse],
    summary="List recent transactions",
)
def get_transactions(
    db: Session = Depends(get_db),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TransactionResponse]:
    transactions = list_transactions(db, limit=limit, offset=offset)
    return [TransactionResponse.model_validate(item) for item in transactions]


@router.get(
    "/{transaction_id}",
    response_model=TransactionResponse,
    summary="Retrieve a transaction and its history",
)
def get_payment(
    transaction_id: str,
    db: Session = Depends(get_db),
) -> TransactionResponse:
    transaction = get_transaction(db, transaction_id)
    return TransactionResponse.model_validate(transaction)


@router.post(
    "/{transaction_id}/process",
    response_model=TransactionResponse,
    summary="Process a pending transaction",
)
def process_payment(
    transaction_id: str,
    request: TransactionProcess,
    db: Session = Depends(get_db),
) -> TransactionResponse:
    transaction = process_pending_transaction(db, transaction_id, request)
    return TransactionResponse.model_validate(transaction)


@router.post(
    "/{transaction_id}/refunds",
    response_model=TransactionResponse,
    summary="Record a full or partial refund",
)
def refund_payment(
    transaction_id: str,
    request: RefundCreate,
    db: Session = Depends(get_db),
) -> TransactionResponse:
    transaction = refund_transaction(db, transaction_id, request.amount)
    return TransactionResponse.model_validate(transaction)
