# ScryTheSpire

An event-driven ingestion pipeline and FastAPI backend for Slay the Spire `.RUN` save files, orchestrated locally on Kubernetes (`kind` + Strimzi + Kafka).

> **Note:** Visual demo / architecture diagram slot — add a screenshot, GIF, or architecture diagram here once available to show the pipeline in action.

## Why ScryTheSpire

Importing `.RUN` save files and querying run analytics directly inside a web request couples file parsing and event ingestion to API latency. ScryTheSpire separates ingestion from serving so run events flow asynchronously through Kafka while FastAPI serves fast, rate-limited queries:

- **Asynchronous Kafka ingestion:** `producer.py` publishes run events to `spire.runs.logged` and `consumer.py` (`scry-worker`) persists parsed runs independently of API traffic.
- **Idempotent batch & file importers:** `import_runner.py` and `import_history.py` scan Steam `.RUN` directories (auto-detected on Windows or set via `STEAM_PATH`), deduplicate runs by seed, and skip malformed files.
- **Complete run parsing:** Extracts each run's deck, relics, and act/room history into SQLAlchemy models (`models.py`).
- **Rate-limited REST API:** `scry-backend` serves paginated runs and win-rate/card/relic statistics with sliding-window rate limits and OpenAPI docs (`/docs`, `/redoc`).
- **One-command local Kubernetes stack:** `start_scry.bat` provisions `kind`, builds and loads `scry-backend:dev`, reconciles Strimzi + Kafka (`4.3.2` in KRaft mode), creates the topic, rolls out deployments, and port-forwards port `8000`.

## Quick Start

### Prerequisites

- Docker Desktop with `kind` and `kubectl` installed (for the local Kubernetes stack)
- Python 3.x (container image uses `python:3.13-slim`) with dependencies in `backend/requirements.txt`

### Run the Local Kubernetes Stack (`kind` + Strimzi)

From the repository root in PowerShell:

```powershell
.\start_scry.bat
```

Once `start_scry.bat` finishes rolling out `scry-backend` and `scry-worker`, it starts port-forwarding on `http://localhost:8000`:

- **Health check:** `GET http://localhost:8000/api/health`
- **Swagger UI:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`

### Run the Backend Directly (`uvicorn`)

For rapid API work outside Kubernetes, run from `backend/`:

```bash
uvicorn main:app --reload
```

## Usage & Architecture

### Pipeline Flow

```text
.RUN files ──▶ producer.py ──▶ Kafka (spire.runs.logged) ──▶ consumer.py (scry-worker) ──▶ Database
                                                                                                │
                                        http://localhost:8000 (port-forward) ◀── scry-backend ◀┘
```

### Example API Requests

List runs (paginated):

```bash
curl "http://localhost:8000/api/runs?limit=10&offset=0"
```

Inspect a single run with deck and relics:

```bash
curl "http://localhost:8000/api/runs/1"
```

Query character win rates:

```bash
curl "http://localhost:8000/api/stats/characterWinrate"
```

### API Reference

#### Runs

| Endpoint | Description |
|---|---|
| `GET /api/runs` | Paginated list of runs |
| `GET /api/runs/{id}` | Single run with deck and relics |

#### Stats

| Endpoint | Description |
|---|---|
| `GET /api/stats/characterWinrate` | Win rate by character |
| `GET /api/stats/topCards` | Most-picked cards |
| `GET /api/stats/cardWinrate` | Win rate by card |
| `GET /api/stats/topRelics` | Most-picked relics |
| `GET /api/stats/relicWinrate` | Win rate by relic |

#### Health

| Endpoint | Description |
|---|---|
| `GET /api/health` | Service health check (never rate-limited) |

## Configuration

### Rate Limiting & Environment Variables

`rate_limit.py` enforces a global sliding-window limiter shared across all clients per route group:

| Group | Limit | Notes |
|---|---|---|
| `runs_list` | 60 req / 60s | |
| `runs_detail` | 120 req / 60s | |
| `stats` | 30 req / 60s | All stats endpoints combined |

Every response returns `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset`; `429` responses include `Retry-After`. Set `RATE_LIMIT_DISABLED=1` to disable rate limiting.

Internal Kafka bootstrap traffic inside the cluster uses `my-cluster-kafka-bootstrap.kafka.svc.cluster.local:9092` with Strimzi `v1` `Kafka` (`4.3.2`, KRaft mode) and `KafkaNodePool` (`dual-role`) manifests in `k8s/kafka.yaml`.

### Project Structure

```text
ScryTheSpire/
├── start_scry.bat        # Local kind + Strimzi + Kafka + app startup script
├── k8s/
│   ├── kafka.yaml        # Strimzi v1 KafkaNodePool and Kafka (4.3.2) manifests
│   ├── configmap.yaml    # Application configuration
│   ├── backend.yaml      # scry-backend Deployment and Service
│   └── worker.yaml       # scry-worker Deployment
└── backend/
    ├── main.py           # FastAPI app entry point
    ├── runs.py           # Routes for /runs
    ├── stats.py          # Routes for /stats
    ├── schemas.py        # Pydantic request/response models
    ├── database.py       # SQLAlchemy engine & session
    ├── models.py         # SQLAlchemy models
    ├── rate_limit.py     # Sliding-window rate limiter
    ├── producer.py       # Publishes run events to Kafka
    ├── consumer.py       # Consumes Kafka events and persists runs
    ├── import_runner.py  # parse_run_data & single-run import
    └── import_history.py # Batch .RUN importer
```

### Known Gaps

- Stats aggregate all characters together (no `?character=` filter yet)
- Abandoned runs count in win-rate denominators
- `minPicks=0` default allows 1-pick cards to show 100%
- `/api/runs` returns full detail on list (no summary/detail split)
- No filtering on the runs list (character, victory, ascension, date)
- No write endpoints; ingestion runs via scripts and Kafka rather than REST upload endpoints
- No frontend yet


# Notes (Before/After Kafka & Kubernetes)

## Before (Direct Local Stack)

- Ran `.run` file ingestion directly on a local stack without Kafka or Kubernetes.
- Parsed `.run` save files and wrote records straight to the database alongside the API layer.
- Required manual multi-step local execution rather than containerized orchestration.

## After (Event-Driven + Local Kubernetes)

- **Asynchronous pipeline:** `producer.py` publishes to Kafka topic `spire.runs.logged`, and `consumer.py` (`scry-worker`) persists data into the database independently of `scry-backend`.
- **Local orchestration:** Runs inside a `kind` cluster (`scry-spire`) managed with Strimzi (`v1` `Kafka` and `KafkaNodePool` in KRaft mode on Kafka `4.3.2`).
- **Automated setup:** `start_scry.bat` builds and loads `scry-backend:dev`, sets up Strimzi/Kafka and topics, rolls out deployments, and forwards port `8000`.

## What I Learnt (12/5/2026)

- `producer.py` acts as the event publisher, packages run data into events and sends them to `spire.runs.logged` Kafka topic, while `consumer.py` deployed as `scry-worker` acts as the event processor and database writer, polling spire.runs.logged for new run events and adds them to database.
- Decoupling ingestion (`producer.py` -> Kafka -> `consumer.py`) from API serving keeps reads responsive and isolates worker restarts.
- Strimzi `v1` CRDs require `KafkaNodePool` definitions and supported Kafka versions.
- Automating cluster checks, image loads, rollout waits, and port-forwarding in `start_scry.bat` makes local Kubernetes workflows repeatable.