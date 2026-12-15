import pytest
from httpx import Response
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Transaction
from tests.conftest import MemoryRedis


def create_payment(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
    idempotency_key: str = "payment-001",
) -> Response:
    return client.post(
        "/api/v1/transactions",
        headers={**api_headers, "Idempotency-Key": idempotency_key},
        json=payment_payload,
    )


def test_create_payment_authorizes_and_records_history(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
):
    response = create_payment(client, api_headers, payment_payload)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "authorized"
    assert body["amount"] == "25.50"
    assert len(body["id"]) == 36
    assert [entry["event_type"] for entry in body["history"]] == [
        "created",
        "authorized",
    ]


def test_same_idempotency_key_returns_same_transaction(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
    database_session: Session,
):
    first = create_payment(client, api_headers, payment_payload)
    second = create_payment(client, api_headers, payment_payload)

    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    count = database_session.scalar(select(func.count()).select_from(Transaction))
    assert count == 1


def test_idempotency_key_cannot_be_reused_with_different_request(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
):
    create_payment(client, api_headers, payment_payload)
    changed_payload = {**payment_payload, "amount": "26.00"}

    response = create_payment(client, api_headers, changed_payload)

    assert response.status_code == 409


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("amount", "0"),
        ("amount", "-2.00"),
        ("amount", "1.005"),
        ("currency", "usd"),
        ("currency", "XYZ"),
        ("customer_email", "not-an-email"),
    ],
)
def test_invalid_payment_fields_are_rejected(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
    field: str,
    value: str,
):
    invalid_payload = {**payment_payload, field: value}

    response = create_payment(client, api_headers, invalid_payload)

    assert response.status_code == 422


def test_simulated_failure_is_recorded_and_cannot_be_refunded(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
):
    failed_payload = {**payment_payload, "simulate_failure": True}
    created = create_payment(client, api_headers, failed_payload)
    transaction_id = created.json()["id"]

    refund = client.post(
        f"/api/v1/transactions/{transaction_id}/refunds",
        headers=api_headers,
        json={},
    )

    assert created.json()["status"] == "failed"
    assert refund.status_code == 409


def test_pending_transaction_can_be_processed(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
):
    pending_payload = {**payment_payload, "simulate_pending": True}
    created = create_payment(client, api_headers, pending_payload)
    transaction_id = created.json()["id"]

    processed = client.post(
        f"/api/v1/transactions/{transaction_id}/process",
        headers=api_headers,
        json={},
    )

    assert created.json()["status"] == "pending"
    assert processed.status_code == 200
    assert processed.json()["status"] == "authorized"
    assert [event["event_type"] for event in processed.json()["history"]] == [
        "created",
        "authorized",
    ]


def test_partial_then_full_refund_updates_status_and_history(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
):
    created = create_payment(client, api_headers, payment_payload)
    transaction_id = created.json()["id"]

    partial = client.post(
        f"/api/v1/transactions/{transaction_id}/refunds",
        headers=api_headers,
        json={"amount": "5.00"},
    )
    full = client.post(
        f"/api/v1/transactions/{transaction_id}/refunds",
        headers=api_headers,
        json={},
    )

    assert partial.status_code == 200
    assert partial.json()["status"] == "authorized"
    assert partial.json()["refunded_amount"] == "5.00"
    assert full.status_code == 200
    assert full.json()["status"] == "refunded"
    assert full.json()["refunded_amount"] == "25.50"
    refund_events = [
        event
        for event in full.json()["history"]
        if event["event_type"] == "refunded"
    ]
    assert [event["amount"] for event in refund_events] == ["5.00", "20.50"]


def test_refund_cannot_exceed_remaining_amount(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
):
    transaction_id = create_payment(client, api_headers, payment_payload).json()["id"]

    response = client.post(
        f"/api/v1/transactions/{transaction_id}/refunds",
        headers=api_headers,
        json={"amount": "25.51"},
    )

    assert response.status_code == 422


def test_get_transaction_returns_history(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
):
    created = create_payment(client, api_headers, payment_payload)

    response = client.get(
        f"/api/v1/transactions/{created.json()['id']}",
        headers=api_headers,
    )

    assert response.status_code == 200
    assert response.json()["id"] == created.json()["id"]
    assert len(response.json()["history"]) == 2


def test_api_key_is_required(
    client: TestClient,
    payment_payload: dict[str, object],
):
    response = client.post(
        "/api/v1/transactions",
        headers={"Idempotency-Key": "payment-unauthorized"},
        json=payment_payload,
    )

    assert response.status_code == 401


def test_not_found_transaction_returns_404(
    client: TestClient,
    api_headers: dict[str, str],
):
    response = client.get(
        "/api/v1/transactions/00000000-0000-0000-0000-000000000000",
        headers=api_headers,
    )

    assert response.status_code == 404


def test_idempotency_survives_redis_failure(
    client: TestClient,
    api_headers: dict[str, str],
    payment_payload: dict[str, object],
    redis_client: MemoryRedis,
):
    class UnavailableRedis:
        def get(self, key: str) -> None:
            from redis.exceptions import ConnectionError

            raise ConnectionError("Redis unavailable")

        def setex(self, key: str, seconds: int, value: str) -> None:
            from redis.exceptions import ConnectionError

            raise ConnectionError("Redis unavailable")

    from app.api.dependencies import get_redis
    from app.main import app

    app.dependency_overrides[get_redis] = UnavailableRedis
    first = create_payment(client, api_headers, payment_payload, "redis-outage")
    second = create_payment(client, api_headers, payment_payload, "redis-outage")
    app.dependency_overrides[get_redis] = lambda: redis_client

    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
