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

The API health check is available at `http://127.0.0.1:8000/api/health`. The
browser origin is `http://127.0.0.1:5173`; cross-origin credentialed requests
are accepted only from explicitly configured origins.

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

## Current scope

Stage 1 implements the API contracts under `/api/health`, `/api/auth`,
`/api/invitations`, `/api/admin`, and `/api/patient`. Sessions use opaque
cookies with hashed server-side tokens, and patient data authorization is
defined for later data routes: a patient owns their records; a researcher needs
an active membership in the requested active study plus an eligible, actively
sharing enrollment with current granted consent; an administrator role alone is
not a health-data grant.

The React UI, Fitbit/provider integration, durable worker, data ingestion,
Parquet storage, research views, and exports are later stages. No live
credentials or real participant health data belong in this workspace.
