import os
from collections.abc import Iterator

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("PAYMENT_API_KEY", "test-api-key")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import get_redis
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Transaction, TransactionEvent


class MemoryRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def setex(self, key: str, seconds: int, value: str) -> None:
        self.values[key] = value


@pytest.fixture
def redis_client() -> MemoryRedis:
    return MemoryRedis()


@pytest.fixture
def database_session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def client(
    database_session: Session,
    redis_client: MemoryRedis,
) -> Iterator[TestClient]:
    def override_database() -> Iterator[Session]:
        yield database_session

    app.dependency_overrides[get_db] = override_database
    app.dependency_overrides[get_redis] = lambda: redis_client
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def api_headers() -> dict[str, str]:
    return {"X-API-Key": "test-api-key"}


@pytest.fixture
def payment_payload() -> dict[str, object]:
    return {
        "customer_id": "customer-123",
        "customer_email": "customer@example.com",
        "amount": "25.50",
        "currency": "USD",
    }
