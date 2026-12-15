class TransactionNotFound(Exception):
    pass


class IdempotencyConflict(Exception):
    pass


class InvalidTransactionState(Exception):
    pass


class InvalidRefundAmount(Exception):
    pass
