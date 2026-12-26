# Clearing Desk | Hybrid Trading Payout Risk & Dispute Engine

A simulated trading platform receives withdrawal requests. Which requests can clear automatically, which need an analyst, and what happens when a trader disputes a completed payment?

Clearing Desk answers these questions with a FastAPI dashboard, deterministic ledger rules, XGBoost scoring, and a LangGraph investigation workflow. PostgreSQL stores both ledger records and durable workflow checkpoints. Redis tracks retries and short bursts of activity.

![Payout queue showing an escalated withdrawal, rule triggers and investigation evidence](docs/dashboard.png)

**Simulation only.** All traders, balances and labels are generated. No broker, bank, market feed, external AI service or API key is required. The app never moves real money.

## Run the full stack

Install Docker Desktop with Linux containers. In the extracted project folder, run

```sh
docker compose up --build
```

Open [Clearing Desk](http://127.0.0.1:8000/) or [interactive API docs](http://127.0.0.1:8000/docs). The dashboard should show PostgreSQL + Redis. The default reviewer token is **demo-review**.

Run `docker compose down` to stop. PostgreSQL keeps its data in the ledger volume. For an intentional reset of all simulated data, run `docker compose down -v` and start again.

## Run without Docker

Use Python 3.12. The local app uses two SQLite files in data/ for the ledger and checkpoints. It enforces uniqueness and counts recent requests through SQL. Redis and PostgreSQL are exercised in full mode only.

On Windows PowerShell, run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app
```

On Linux or macOS, run

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app
```

Use one server process. On macOS, install libomp if XGBoost reports a missing OpenMP library. Both modes serve the same web page. The first launch trains a small model and creates nine sample transactions across eight trader accounts. To start with just accounts, set SEED_DEMO=0 before initializing a new database.

## Three-minute demo

1. Open **Accounts**. Theo Chen starts with $8,450 on hold and $21,550 available. Return to **Payouts** and inspect the flagged transfer. Review its device, destination, score and ledger entries.
2. Choose **Reject**, enter a note and the demo token. The hold falls to zero. Accounts now shows $30,000 available for Theo. The release entry preserves the audit trail.
3. Open **Disputes**, select Iris Bell, inspect the settlement and choose **Refund** or **Dismiss**. A refund restores the amount to available funds. Dismissing preserves the original payment.
4. Select **New payout**. Submit $100 for Mira Shah using a saved destination and an unchanged device. Then try $5,000. The amount rule always sends the second example to human review. Try an unverified trader to see validation.
5. Repeat the API request below twice. The payout ID stays the same. Change the amount while keeping the key to see HTTP 409.

```bash
curl http://127.0.0.1:8000/api/payouts \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: sample-payout-001' \
  -d '{"account":"T101","cents":12500,"destination":"saved","device":false}'
```

## Decision flow

```mermaid
flowchart TD
    A[Request] --> B{Existing account and key?}
    B -->|Yes| C[Return current payout or conflict]
    B -->|No| D{Valid identity, amount and balance?}
    D -->|No| E[Decline without moving funds]
    D -->|Yes| F[Check velocity, score and reserve funds]
    F --> G{Escalation triggered?}
    G -->|Yes| H[Gather evidence and interrupt]
    H -->|Reject| I[Release hold]
    H -->|Approve| J[Settle payout]
    G -->|No| J
    J -->|Claim filed| K[Investigate and interrupt]
    K -->|Refund| L[Return paid funds]
    K -->|Dismiss| M[Keep settlement]
```

### Ledger and retries

- Integer USD cents prevent floating-point rounding in the ledger. Each account maintains **opening = available + held + paid**. Each journal entry has three deltas that sum to zero. Database constraints enforce these invariants.
- A row lock on the account serializes simultaneous requests. The Redis lookup uses the account ID and request key, with a 24-hour TTL. A unique SQL constraint remains effective after cache expiry or a Redis restart. A fresh key represents a new intent.
- The rolling 60-second window uses a Redis sorted set. The score uses the larger count from Redis and SQL. A failed SQL write may leave a temporary Redis entry that conservatively increases the count. During a Redis error, retry with the same key because SQL may already have committed.
- Escalation occurs at $5,000, a fourth request within 60 seconds, a changed device, a new destination on an account under 30 days old, or a model score of 55 or more. These are illustrative policies. Unverified accounts, insufficient funds and amounts outside $0.01–$25,000 cannot proceed.
- LangGraph selects ledger, activity, identity and claim tools using explicit rules. A human decides the outcome. Each payout review and dispute has its own checkpoint thread. Resuming a graph records the decision. A separate SQL transaction journals the movement. Startup reconciles pending cases after a crash between those writes.
- A rejected payout creates a compensating release entry. A refund creates a separate reversal of a settled payment. The application allows one dispute per payout.

### Model experiment

Run `python -m app.risk` in the activated environment to reproduce the synthetic holdout evaluation. The generator uses seed 42 and creates 6,000 transactions. XGBoost trains on 4,800 rows using the amount, prior request count, account age, new destination and device change. The remaining 1,200 rows are held out.

At a model-only threshold of 0.55 the reference run flagged 189 rows, with precision 0.725 and recall 0.493. The score represents a synthetic label learned from a simulated process. These numbers cannot establish real-world fraud detection performance. Hard rules operate independently of the model.

### API

| Method | Route | Purpose |
| --- | --- | --- |
| GET | /api/state | Dashboard accounts, payouts and journal |
| POST | /api/payouts | Submit a request with Idempotency-Key |
| POST | /api/payouts/{id}/disputes | File a duplicate, missing or unauthorized claim |
| POST | /api/payouts/{id}/decision | Send action and note with X-Reviewer-Token |

## Tests and development

Run `python -m pytest -q` in the activated environment. The service integration test skips unless TEST_PG and TEST_REDIS are configured. Use isolated disposable services. The test creates and drops a randomly named PostgreSQL database and writes Redis keys. The GitHub Actions workflow provisions these services and includes a Compose startup check.

| Source | Responsibility |
| --- | --- |
| app/main.py | FastAPI, input validation, sample data and lifecycle |
| app/engine.py | Ledger transitions, Redis checks and recovery |
| app/investigator.py | Evidence tools, conditional routing, interrupt and resume |
| app/storage.py | SQL models, constraints and transactions |
| app/risk.py | Synthetic data, training and evaluation |
| app/static/ | Browser dashboard |
| tests/test_engine.py | Validation, retries, concurrency, recovery and disputes |

### Scope

Keep this demo on localhost. The shared reviewer token, public simulation endpoints and client-supplied device signals are designed for a portfolio demonstration. A deployment handling real funds would require authenticated identities, independent controls over approvals, verified external evidence, protected audit storage, reconciliation with payment providers and validation on representative data. The graph uses deterministic tool selection and requires no LLM.

See [PUBLISH.md](PUBLISH.md) for the GitHub walkthrough.
