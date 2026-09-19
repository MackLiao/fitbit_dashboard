# Fieldwork

Fieldwork is a local research workspace for a Fitbit data study. This first
stage provides the invitation-only FastAPI foundation: PostgreSQL migrations,
account sessions, study-scoped roles, patient participation and consent,
auditing, and a small synthetic demo bootstrap.

## Local setup

Run these commands from anywhere inside a native macOS checkout. `git rev-parse`
finds that checkout, and the quoted variable handles a path containing spaces.

```sh
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT/backend"
PYTHON_311=/Users/mackliao/.pyenv/versions/3.11.12/bin/python3.11
/opt/homebrew/bin/uv sync --frozen --python "$PYTHON_311"
cp ../.env.example .env
```

Edit `backend/.env` before migrating. Set `DATABASE_URL` to a local PostgreSQL
14+ database and leave the service bound to the supplied loopback origin. For
example, after creating a local development database:

```sh
createdb fieldwork
DATABASE_URL='postgresql+psycopg://YOUR_POSTGRES_ROLE@127.0.0.1:5432/fieldwork' \
  /opt/homebrew/bin/uv run --frozen alembic upgrade head
```

Use the same `DATABASE_URL` in `backend/.env` for the API and CLI. Start the
service on the native development address expected by the Vite proxy:

```sh
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT/backend"
/opt/homebrew/bin/uv run --frozen uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The API health check is available at `http://127.0.0.1:8000/api/health`, and
safe pre-login demo/provider capability flags are at
`http://127.0.0.1:8000/api/runtime`. The browser origin is
`http://127.0.0.1:5173`; cross-origin credentialed requests are accepted only
from explicitly configured origins.

## Database tests

Tests use PostgreSQL only. They reject SQLite and any database whose name does
not begin with `fitbit_test_`, then create a private schema and run the Alembic
migration for every test.

```sh
createdb fitbit_test_fieldwork
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT/backend"
TEST_DATABASE_URL='postgresql+psycopg://YOUR_POSTGRES_ROLE@127.0.0.1:5432/fitbit_test_fieldwork' \
  /opt/homebrew/bin/uv run --frozen pytest tests/test_foundation.py -q
```

Run the static checks with:

```sh
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT/backend"
/opt/homebrew/bin/uv run --frozen ruff format --check .
/opt/homebrew/bin/uv run --frozen ruff check .
```

## Explicit bootstrap commands

Migrations, account creation, and demo data never run when the API is imported.
Create an initial administrator only through the CLI:

```sh
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT/backend"
/opt/homebrew/bin/uv run --frozen fieldwork bootstrap-admin \
  --email admin@your-lab.example --password 'choose-a-long-local-password'
```

For a local synthetic demonstration only, set `DEMO_MODE=true` in
`backend/.env` and invoke:

```sh
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT/backend"
/opt/homebrew/bin/uv run --frozen fieldwork demo-bootstrap
```

The idempotent demo contains one study and these synthetic accounts, all using
the password `fieldwork-demo-only` unless `--password` is supplied:

| Role | Account |
| --- | --- |
| Administrator | `admin@example.test` |
| Researcher | `researcher@example.test` |
| Patient | `patient@example.test` |

The consent-writing route is disabled unless `DEMO_MODE=true` outside
production. When enabled, it records only `demo-nonproduction-v1`; the record
is explicitly nonproduction and is not a claim of study approval, participant
consent, or ethics review.

## Ingestion worker and synthetic fixture

The API never starts a scheduler. Run the durable worker explicitly in a
separate local process after migrations:

```sh
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT/backend"
/opt/homebrew/bin/uv run --frozen fieldwork worker once
/opt/homebrew/bin/uv run --frozen fieldwork worker drain --max-jobs 20
/opt/homebrew/bin/uv run --frozen fieldwork worker loop --poll-seconds 5
```

Across the ingestion and export queues, due work is claimed in stable
`(created_at, id)` order. `next_run_at` and an expired lease only make a job
eligible; a retry keeps its original position after its bounded backoff delay.
Concurrent workers use PostgreSQL `SKIP LOCKED`, so a locked earliest job does
not block another eligible job from being claimed.

In explicit non-production demo mode, a patient can download/upload the
documented synthetic ZIP and connect a visibly mock source. The worker uses the
same archive parsing, authorization, normalization, and atomic publication path
for both. Generate a deterministic local sample with:

```sh
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT/backend"
DEMO_MODE=true /opt/homebrew/bin/uv run --frozen fieldwork generate-sample-archive \
  --output /tmp/fieldwork-sample.zip --seed lab-demo
```

See [the exact synthetic archive and normalization contract](docs/data-contract.md).
Private raw archives, normalized Parquet, and future export artifacts are stored
below `PRIVATE_STORAGE_ROOT` (default `.local/private-data`) using generated
relative database paths. Keep that root out of version control and ordinary
shared folders.

## Current scope

The backend now provides invitation-only accounts and study-scoped consent,
patient-owned synthetic contribution upload/source controls, durable job
receipts, private raw/Parquet storage, immutable current dataset and daily
summary revisions, canonical sleep-session revisions, and an explicit worker
CLI. Sessions use opaque cookies with hashed server-side tokens. A patient owns
their records; a researcher needs an active membership in the requested active
study plus an eligible, actively sharing enrollment with current granted
consent; an administrator role alone is not a health-data grant. Collection can
continue when any qualifying active study enrollment remains; disconnecting a
source stops that source.

The React UI, research-query API, reproducible export API, three-year demo
history seed, real Google OAuth/account linking, and Google Takeout support are
later stages. The current Google Health mapper is a disabled schema/pagination
boundary only; no live credentials or real participant health data belong in
this workspace.
