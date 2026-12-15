# Payment Processing Simulator

An educational REST API for payment transaction management, built with FastAPI,
PostgreSQL, SQLAlchemy, Pydantic, Redis, Docker, and Pytest. This project is a
**simulator only**: it does not connect to Visa, banks, card networks, or any
payment processor, and it never handles real money or card data.

## What it demonstrates

- Typed REST endpoints with request validation and API-key authentication.
- PostgreSQL persistence using SQLAlchemy and versioned Alembic migrations.
- Durable idempotency backed by a unique database constraint; Redis accelerates
  repeat requests but is not the source of truth.
- Atomic transaction updates and append-only transaction history events.
- Full and partial refunds with amount and state checks.
- Structured JSON request/application logs and liveness/readiness checks.
- Focused API integration tests using an isolated SQLite database.
- Docker Compose services and a GitHub Actions test workflow.

## Architecture

```text
app/
  api/
    dependencies.py             API-key and infrastructure dependencies
    routes/transactions.py      Versioned transaction REST endpoints
  core/
    config.py                   Environment-based settings
    logging.py                  JSON logs and HTTP request timing
  db/
    base.py                     SQLAlchemy declarative base
    session.py                  Engine, session factory, request dependency
  models/transaction.py         Transaction and transaction-event ORM models
  schemas/transaction.py        Validated API request/response models
  services/
    errors.py                   Domain errors for API translation
    idempotency.py              Request fingerprints and Redis cache helpers
    payment_service.py          Payment, history, lookup, and refund operations
  utils/ids.py                  UUID transaction ID generation
migrations/                     Alembic environment and initial schema migration
tests/                          API integration tests
.github/workflows/ci.yml        GitHub Actions test job
```

### Transaction and idempotency design

The simulator immediately moves a successful request from `pending` to
`authorized`; a request with `simulate_failure: true` ends in `failed`. Set
`simulate_pending: true` to leave a transaction pending, then use the process
endpoint to authorize it or simulate a decline. Each state change is recorded
in `transaction_events`. A partial refund leaves the transaction `authorized`;
once the cumulative refunded amount equals the original amount, the status
becomes `refunded`.

Clients must send an `Idempotency-Key` when creating a payment. The database
stores a fingerprint of the original request and enforces a unique key. Reusing
the same key and same payload returns the original transaction; reusing it with
a different payload returns `409 Conflict`. Redis caches the key lookup for
speed, but database constraints preserve correctness through Redis outages.

## Requirements

- Python 3.10 or later (the Docker image uses Python 3.12).
- Docker Desktop with Docker Compose, or local PostgreSQL and Redis instances.
- Git for source control.

No paid service or external payment API is used.

## Run locally on Windows

From PowerShell in the repository root:

1. Copy the sample environment file and edit the local secrets:

   ```powershell
   Copy-Item .env.example .env
   ```

   Set unique local values for `PAYMENT_API_KEY` and `POSTGRES_PASSWORD`.
   Do not commit `.env`.

2. Start PostgreSQL and Redis:

   ```powershell
   docker compose up -d db redis
   ```

3. Create and activate a virtual environment, then install dependencies:

   ```powershell
   py -3.10 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

4. Apply the database migration and run the API:

   ```powershell
   alembic upgrade head
   uvicorn app.main:app --reload
   ```

   The API is at `http://127.0.0.1:8000`; interactive OpenAPI docs are at
   `http://127.0.0.1:8000/docs`.

### Run the complete stack with Docker Compose

After creating and editing `.env` as above:

```powershell
docker compose up --build -d
docker compose logs -f api
```

Compose applies the Alembic migration before starting the API. Stop the
services with `docker compose down`; add `-v` only if you intentionally want
to delete the local PostgreSQL and Redis data volumes.

### Run tests

Tests use SQLite and an in-memory Redis fake; they do not require running
PostgreSQL, Redis, or Docker:

```powershell
python -m pytest -q
```

## API

All transaction endpoints are under `/api/v1` and require this header:

```text
X-API-Key: <the PAYMENT_API_KEY configured in your environment>
```

If `PAYMENT_API_KEY` is not set, transaction endpoints return `503` rather than
running without authentication. Health endpoints are public.

Supported currency codes are `AUD`, `CAD`, `EUR`, `GBP`, `INR`, `JPY`, and
`USD`. Amounts must be positive and have at most two fractional digits.
The simulator stores customer identifiers and email addresses only; it does
not accept PAN, CVV, or other card credentials.

### Create and process a transaction

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/v1/transactions" `
  -H "Content-Type: application/json" `
  -H "X-API-Key: $env:PAYMENT_API_KEY" `
  -H "Idempotency-Key: order-10001" `
  -d '{"customer_id":"customer-123","customer_email":"person@example.com","amount":"25.50","currency":"USD"}'
```

The response contains the generated transaction ID, current status, refunded
total, and event history. Add `"simulate_failure": true` to get a simulated
processor decline with status `failed`.

To leave the payment pending, add `"simulate_pending": true` instead. Pending
payments can be processed once:

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/v1/transactions/<transaction-id>/process" `
  -H "Content-Type: application/json" `
  -H "X-API-Key: $env:PAYMENT_API_KEY" `
  -d '{}'
```

Add `{"simulate_failure":true}` as the request body to simulate a decline
during processing.

### Retrieve and list transactions

```powershell
curl.exe "http://127.0.0.1:8000/api/v1/transactions/<transaction-id>" `
  -H "X-API-Key: $env:PAYMENT_API_KEY"

curl.exe "http://127.0.0.1:8000/api/v1/transactions?limit=20&offset=0" `
  -H "X-API-Key: $env:PAYMENT_API_KEY"
```

The detail response includes the complete transaction history. List pagination
supports `limit` from 1 to 100 and a non-negative `offset`.

### Refund a transaction

Send `{}` to refund the remaining balance, or specify an amount for a partial
refund:

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/v1/transactions/<transaction-id>/refunds" `
  -H "Content-Type: application/json" `
  -H "X-API-Key: $env:PAYMENT_API_KEY" `
  -d '{"amount":"5.00"}'
```

Only authorized transactions can be refunded. Refunds greater than the
remaining amount are rejected.

### Status and common errors

| HTTP status | Meaning |
| --- | --- |
| `201` | Transaction created and simulated |
| `200` | Transaction read or refund recorded |
| `401` | Missing or invalid API key |
| `404` | Transaction ID not found |
| `409` | Idempotency key conflict or refund not allowed in current state |
| `422` | Invalid request fields or refund amount |
| `503` | Authentication is not configured, or the database is unavailable |

- `GET /health/live` reports whether the process is running.
- `GET /health/ready` checks PostgreSQL and Redis. It reports `degraded` if
  Redis is offline; payment idempotency still remains protected by PostgreSQL.
- `GET /docs` and `GET /openapi.json` provide interactive/API schema docs.

## Configuration

Copy `.env.example` to `.env`. The application reads:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy URL, e.g. `postgresql+psycopg://...` |
| `REDIS_URL` | Redis connection URL |
| `PAYMENT_API_KEY` | Required shared API key for transaction endpoints |
| `IDEMPOTENCY_TTL_SECONDS` | Redis cache lifetime; database idempotency is durable |
| `ENVIRONMENT` | Deployment environment label |
| `LOG_LEVEL` | Python logging level |

Keep actual credentials in environment variables or a secrets manager, never in
source control. The API key is a simple educational shared-secret mechanism,
not a substitute for production identity, authorization, key rotation, TLS, or
payment-industry compliance controls.

## Pushing to the existing GitHub repository

Review the staged diff and make a local commit, then push the `main` branch:

```powershell
git status
git add .
git diff --cached
git commit -m "Build payment processing simulator"
git push -u origin main
```

These commands have not been run as part of this implementation. If the remote
repository already has commits absent from this local checkout, fetch and
integrate that history before pushing.
