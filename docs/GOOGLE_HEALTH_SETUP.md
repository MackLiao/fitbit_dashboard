# Google Health credential setup

This setup validates a Google OAuth client file locally. It does not contact
Google, enable the application's Google Health integration, exchange an OAuth
code, store a token, or publish health data into Fieldwork.

## 1. Configure the Google Cloud OAuth client

In the Google Cloud project that has the Google Health API enabled:

1. Create a separate OAuth 2.0 client with the application type **Web
   application**, named for local verification. Preserve existing study clients.
2. Add this exact authorized redirect URI for the local diagnostic:

   ```text
   http://127.0.0.1:8765/oauth/callback
   ```

3. Download that client's JSON file if the browser supports it.

The installer accepts the top-level `web` OAuth client JSON format, not an
installed-app file, service-account key, API key, Gmail password, or bare secret.
If a download is unavailable, the same JSON structure can be assembled locally
from the client details and verified registered callback. Keep that file private;
do not paste its contents into chat. A locally assembled file still needs the
same validation and cannot establish API access by itself.

The loopback redirect above belongs to the isolated credential and schema
diagnostic. An application OAuth callback must be registered separately; it is
not the Fieldwork demo application's port or callback.

## 2. Validate the downloaded file without writing anything

From the repository root, run:

```sh
python3 scripts/google-health-credentials.py check /secure/path/client_secret.json
```

The command validates the local file shape, Google endpoint fields, and the
registered redirect URI. It does not test Google API access.

If the client uses a different already-registered safe redirect URI, pass it
explicitly and ensure the value exactly matches an entry in `web.redirect_uris`:

```sh
python3 scripts/google-health-credentials.py check /secure/path/client_secret.json \
  --redirect-uri https://example.org/oauth/callback
```

An HTTP redirect is accepted only for literal loopback IP addresses or
`localhost`. A remote callback must use HTTPS. Redirects with credentials, query
parameters, or fragments are rejected.

## 3. Install the local environment file

After the check succeeds, run:

```sh
python3 scripts/google-health-credentials.py install /secure/path/client_secret.json
```

This creates `.local/google-health/environment.sh`. The file has mode `0600`; its
containing local directories have mode `0700`. It exports only:

```text
GOOGLE_OAUTH_CLIENT_ID
GOOGLE_OAUTH_CLIENT_SECRET
GOOGLE_OAUTH_REDIRECT_URI
```

The installer does not overwrite `.env`, set `GOOGLE_HEALTH_ENABLED=true`, source
the downloaded JSON, or make network requests. It refuses to replace an existing
environment file unless you inspect it and explicitly rerun with `--replace`:

```sh
python3 scripts/google-health-credentials.py install /secure/path/client_secret.json --replace
```

Source the local file only in the terminal used for the standalone diagnostic:

```sh
. ./.local/google-health/environment.sh
```

Keep the client JSON and generated environment file private. The generated
environment file is ignored through `.local/`; store a downloaded client JSON
outside the repository or confirm it is ignored before use. Do not add either to
source control or copy their values into `.env`.

Share only the downloaded file's local path when requesting setup assistance.
If a client secret has been pasted into chat or another shared location, replace
it in the Cloud Console and download the updated JSON before using real data.

## 4. Run the isolated one-day diagnostic

The diagnostic uses the fixed literal loopback callback above, opens the
system browser, and reads one UTC day only. From the repository root, after
you have sourced the private environment file, run:

```sh
/opt/homebrew/bin/uv --directory backend run --frozen --no-env-file \
  python ../scripts/google-health-probe.py --date YYYY-MM-DD
```

Replace `YYYY-MM-DD` with the UTC day to inspect. If `--date` is omitted, the
command selects the preceding UTC day. That window is not a Fitbit civil-day
total. The command reads only the three Google Health read scopes and performs
no write, enrollment, database, application Settings, worker, or demo-consent
operation. It keeps the OAuth token in memory and never writes it, a callback
code, health values, an account identifier, or a raw response to disk or the
terminal.

The output reports the linked-account status and each stream's safe status and
record count. Exit status `0` means all three streams returned at least one
compatible record. Exit status `2` means a partial diagnostic, including an
empty endpoint, a missing grant, or an unsupported/incomplete record. Exit
status `1` means authorization, account-linking, identity, or API access did
not complete. An empty endpoint is accessible but does not establish schema
compatibility.

The OAuth client remains subject to its Cloud project's consent-screen and
testing-user policy. A browser may show the shared project brand even for a
new local client. Enable the Google Health API in that project and authorize
only an account that the project permits for testing; do not add client values
or test-user addresses to repository files.

Each diagnostic run creates a new authorization session. Complete consent only
from the latest sign-in link opened for the currently running diagnostic. A
callback from an older link is declined in the browser and does not stop the
current wait or exchange its code; return to the latest link to finish the
current session.

### When the date with data is unknown

The isolated `app.google_discovery.discover_google_health_dates` helper accepts
the same memory-only grant and an explicit half-open UTC date range of at most
1,096 days. It checks the linked identity and searches only the three authorized
Google-wearables reconciled streams. It requests five records per page, follows
empty intermediate pages, and stops at the first populated page per stream.
The ceiling is one identity request plus five pages for each stream.

The result reports found UTC dates and sample validation, not a complete import
or the newest date in the account. Steps use the interval start, heart rate uses
the sample instant, and sleep uses the session end. A finished empty search
means no matching reconciled wearable records were returned inside this range;
it says nothing about other dates or source families. Failed or truncated
searches remain incomplete. Health values, identifiers, tokens, and raw
responses stay out of the report and are not saved.

Run discovery and validation within one authorization process. Once that
process exits, its token is discarded; a later search needs fresh authorization.

## Application connection (implemented; opt-in)

The app now has its own Google connection flow, encrypted refresh grants, real
study consent documents, background collection and patient controls. The native
launcher remains a synthetic demonstration and keeps Google disabled. Do not
attach real data to demo accounts or a seeded demonstration database.

Prepare the application configuration from the existing private client JSON:

```sh
backend/.venv/bin/python scripts/google-health-app-env.py \
  .local/google-health/oauth-client.json \
  --callback http://127.0.0.1:5180/api/patient/sources/google/callback
```

This creates `.local/google-health/application.env` with private permissions and a
new encryption key. It never overwrites that file, prints its values, calls Google
or changes a running service. It contains dotenv configuration, **not a shell
script**. Register the exact callback printed by the script in the existing Cloud
OAuth web client. The old port-8765 callback remains for diagnostics. Registration
is a Google Console action; preparing a local file does not establish registration.
The callback must exactly match Google's configuration.
[Google web-server OAuth documentation](https://developers.google.com/identity/protocols/oauth2/web-server).

For the lab, use the real HTTPS callback
`https://YOUR_LAB_HOST/api/patient/sources/google/callback` when preparing the file.
Use a fresh, non-demo database, apply migrations through `20261004_0009`, and keep
the API and worker on the same settings and private storage root. The existing
administrator bootstrap and invitation workflows create personal dashboard
accounts. In **Admin → Studies → Study consent**, save the lab-supplied document
and version. The invited participant reads and accepts it in **Participation**,
then uses **Contribute → Connect Fitbit** with their own Google/Fitbit account.
The app checks that Google has a linked health identity and stores no Google
password or email identity. Personal accounts are the implemented account model;
the study-specific research-account program is not implemented.

For a manual local installation, use a dotenv loader for both your ordinary
protected application environment and the Google file. Run API and worker in
separate supervised processes. For example, from the repository root:

```sh
backend/.venv/bin/python -m dotenv -f /secure/fieldwork-app.env run -- \
  backend/.venv/bin/python -m dotenv -f .local/google-health/application.env run -- \
  backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log

backend/.venv/bin/python -m dotenv -f /secure/fieldwork-app.env run -- \
  backend/.venv/bin/python -m dotenv -f .local/google-health/application.env run -- \
  backend/.venv/bin/fieldwork worker loop --poll-seconds 2
```

The ordinary app environment must specify the fresh database, private storage,
web origin and `DEMO_MODE=false`. Serve the frontend at that origin with its
`/api` proxy pointing at this API. Do not source `application.env` as executable
shell code. The existing `scripts/fieldwork` launcher intentionally forces demo
mode and is not the live launcher.

For the lab package, set `FIELDWORK_GOOGLE_ENV_FILE` to the protected dotenv file,
then opt in using both Compose files:

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.google.yaml up -d api worker web
```

Follow the existing lab initialization/migration steps in `OPERATIONS.md` first.
The overlay passes the protected file to API and worker only. Do not run
`docker compose config` into shared logs because resolved configuration can
contain secrets. Back up the encryption key through the lab's credential vault,
separately from database/storage backups. Restoring the database without the same
key requires participants to reconnect; do not regenerate the key on each deploy.

### Collection and disconnect behavior

- OAuth attempts expire after ten minutes, are single-use, and are tied to the
  signed-in dashboard session and connection generation. PKCE protects the code
  exchange. Access tokens stay in memory; refresh tokens and PKCE verifiers are
  encrypted. Actual returned scopes determine which streams can be collected.
- A grant requires a current non-demo consent document in at least one active,
  eligible, sharing study. A changed document suspends that study's research access
  until renewed agreement; another valid study can still authorize collection.
  Consent and source state are checked before fetch, between pages and at publish.
- Each job fetches today plus one historical UTC day. Initial backfill proceeds
  backwards for up to the configured 1,095 days. After backfill, the default
  thirty-minute cadence continues today's collection and a rotating historical
  day. A full historical reconciliation cycle can therefore take several weeks;
  late changes are corrected when that date is revisited. This is not a claim of
  continuous device streaming or immediate historical correction detection.
- Steps are selected by interval start, heart rate by sample time, sleep by session
  end. Reconciled Google-wearables records preserve observed offsets, sleep stages
  and provenance. Complete successful windows replace the prior source snapshot,
  including empty windows. Ungranted or failed streams never count as empty data.
  Any failed requested window leaves the job's previous dataset and cursor intact.
  [Google reconcile endpoint](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile).
- Requests have page, point, response-size and publication limits. Heart-rate
  reconciliation processes one local day plus exact timestamp peers at a time,
  so unrelated neighboring history does not exhaust its memory guard. Limit or
  schema failures are explicit receipts; they do not publish partial results.
- Disconnect cancels queued/running jobs, changes the connection generation,
  removes the local grant and pending authorization attempts, and attempts Google
  revocation. If Google is unreachable, local collection still stops; the user
  can remove the app from Google account connections. Existing research records
  and immutable revisions remain under the lab's stated retention policy.

### Verification boundary

The earlier isolated diagnostic successfully mapped twelve real samples (steps,
heart rate and sleep), without importing them into the app. The application flow
is exercised with isolated PostgreSQL fixtures and controlled OAuth/HTTP responses.
A real **in-app** authorization, background refresh and persisted live sync still
need verification after registering the application callback and supplying the
lab's actual study document. No real patient data has been attached to demo users,
and no live deployment is claimed.
