import uuid


def new_transaction_id() -> str:
    return str(uuid.uuid4())
