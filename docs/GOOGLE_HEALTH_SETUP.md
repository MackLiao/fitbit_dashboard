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

## Current boundary

This diagnostic is an operator-only verification boundary. Fieldwork's
application Google Health transport remains disabled, and its accounts and
consent path remain synthetic demonstration data. A reviewed real
enrollment/consent design must precede any application data publication.
