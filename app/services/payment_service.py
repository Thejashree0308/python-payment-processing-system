import logging
from decimal import Decimal

from redis import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models.transaction import (
    Transaction,
    TransactionEvent,
    TransactionEventType,
    TransactionStatus,
)
from app.schemas.transaction import TransactionCreate, TransactionProcess
from app.services.errors import (
    IdempotencyConflict,
    InvalidRefundAmount,
    InvalidTransactionState,
    TransactionNotFound,
)
from app.services.idempotency import (
    cache_transaction_id,
    read_cached_transaction_id,
    request_fingerprint,
)

logger = logging.getLogger(__name__)


def _transaction_by_key(db: Session, idempotency_key: str) -> Transaction | None:
    statement = (
        select(Transaction)
        .options(selectinload(Transaction.history))
        .where(Transaction.idempotency_key == idempotency_key)
    )
    return db.scalar(statement)


def _verify_same_request(transaction: Transaction, fingerprint: str) -> None:
    if transaction.request_hash != fingerprint:
        raise IdempotencyConflict(
            "The idempotency key was already used with a different request."
        )


def create_transaction(
    db: Session,
    redis_client: Redis,
    request: TransactionCreate,
    idempotency_key: str,
) -> Transaction:
    fingerprint = request_fingerprint(request)
    cached = read_cached_transaction_id(redis_client, idempotency_key)
    transaction = None

    if cached:
        cached_fingerprint, cached_transaction_id = cached
        if cached_fingerprint != fingerprint:
            raise IdempotencyConflict(
                "The idempotency key was already used with a different request."
            )
        cached_transaction = db.get(Transaction, cached_transaction_id)
        if cached_transaction and cached_transaction.idempotency_key == idempotency_key:
            _verify_same_request(cached_transaction, fingerprint)
            transaction = _transaction_by_key(db, idempotency_key)

    if transaction is None:
        transaction = _transaction_by_key(db, idempotency_key)
    if transaction:
        _verify_same_request(transaction, fingerprint)
        cache_transaction_id(redis_client, idempotency_key, fingerprint, transaction.id)
        return transaction

    transaction = Transaction(
        idempotency_key=idempotency_key,
        request_hash=fingerprint,
        customer_id=request.customer_id,
        customer_email=str(request.customer_email),
        amount=request.amount,
        currency=request.currency,
        status=TransactionStatus.PENDING,
    )
    transaction.history.append(
        TransactionEvent(
            event_type=TransactionEventType.CREATED,
            amount=request.amount,
            details="Payment request accepted by simulator.",
        )
    )

    if request.simulate_failure:
        transaction.status = TransactionStatus.FAILED
        transaction.history.append(
            TransactionEvent(
                event_type=TransactionEventType.FAILED,
                amount=request.amount,
                details="Simulated processor decline.",
            )
        )
    elif not request.simulate_pending:
        transaction.status = TransactionStatus.AUTHORIZED
        transaction.history.append(
            TransactionEvent(
                event_type=TransactionEventType.AUTHORIZED,
                amount=request.amount,
                details="Payment authorized by simulator.",
            )
        )

    db.add(transaction)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _transaction_by_key(db, idempotency_key)
        if existing is None:
            raise
        _verify_same_request(existing, fingerprint)
        transaction = existing
    else:
        db.refresh(transaction)

    cache_transaction_id(redis_client, idempotency_key, fingerprint, transaction.id)
    logger.info(
        "Transaction processed",
        extra={"event": "transaction_processed", "transaction_id": transaction.id},
    )
    return transaction


def process_pending_transaction(
    db: Session,
    transaction_id: str,
    request: TransactionProcess,
) -> Transaction:
    statement = (
        select(Transaction)
        .options(selectinload(Transaction.history))
        .where(Transaction.id == transaction_id)
        .with_for_update()
    )
    transaction = db.scalar(statement)
    if transaction is None:
        raise TransactionNotFound(f"Transaction '{transaction_id}' was not found.")
    if transaction.status != TransactionStatus.PENDING:
        raise InvalidTransactionState("Only pending transactions can be processed.")

    if request.simulate_failure:
        transaction.status = TransactionStatus.FAILED
        event_type = TransactionEventType.FAILED
        details = "Simulated processor decline."
    else:
        transaction.status = TransactionStatus.AUTHORIZED
        event_type = TransactionEventType.AUTHORIZED
        details = "Payment authorized by simulator."
    transaction.history.append(
        TransactionEvent(
            event_type=event_type,
            amount=transaction.amount,
            details=details,
        )
    )
    db.commit()
    db.refresh(transaction)
    logger.info(
        "Pending transaction processed",
        extra={"event": "transaction_processed", "transaction_id": transaction.id},
    )
    return transaction


def get_transaction(db: Session, transaction_id: str) -> Transaction:
    statement = (
        select(Transaction)
        .options(selectinload(Transaction.history))
        .where(Transaction.id == transaction_id)
    )
    transaction = db.scalar(statement)
    if transaction is None:
        raise TransactionNotFound(f"Transaction '{transaction_id}' was not found.")
    return transaction


def list_transactions(db: Session, limit: int, offset: int) -> list[Transaction]:
    statement = (
        select(Transaction)
        .options(selectinload(Transaction.history))
        .order_by(Transaction.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(statement).all())


def refund_transaction(
    db: Session,
    transaction_id: str,
    refund_amount: Decimal | None,
) -> Transaction:
    statement = (
        select(Transaction)
        .options(selectinload(Transaction.history))
        .where(Transaction.id == transaction_id)
        .with_for_update()
    )
    transaction = db.scalar(statement)
    if transaction is None:
        raise TransactionNotFound(f"Transaction '{transaction_id}' was not found.")
    if transaction.status != TransactionStatus.AUTHORIZED:
        raise InvalidTransactionState("Only authorized transactions can be refunded.")

    remaining_amount = transaction.amount - transaction.refunded_amount
    amount = refund_amount if refund_amount is not None else remaining_amount
    if amount <= 0 or amount > remaining_amount:
        raise InvalidRefundAmount(
            f"Refund amount must be greater than zero and at most {remaining_amount}."
        )

    transaction.refunded_amount += amount
    if transaction.refunded_amount == transaction.amount:
        transaction.status = TransactionStatus.REFUNDED
    transaction.history.append(
        TransactionEvent(
            event_type=TransactionEventType.REFUNDED,
            amount=amount,
            details="Refund recorded by simulator.",
        )
    )
    db.commit()
    db.refresh(transaction)
    return transaction
