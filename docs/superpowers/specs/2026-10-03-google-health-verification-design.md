# Google Health credential and data verification

Requested October 3, 2026: securely load Google Cloud credentials, verify the current
Fitbit/Google Health schema, adapt Fieldwork to real data, and evaluate participant
account onboarding. The operator reports Google Health API is already enabled.
At the start of planning, no OAuth client JSON or authorized user token had been
supplied. The operator subsequently provided the client values and explicitly
requested local JSON creation because the embedded browser could not download
the file. The private credential file and environment exports are installed;
their permissions, Git exclusion, and registered loopback callback were checked.
On October 4, the live diagnostic verified client authorization, a linked health
identity, all three read scopes, and access to the reconciled endpoints. The
selected `2026-10-02` UTC day returned zero records in each stream. A subsequent
bounded three-year search found populated steps, heart-rate, and sleep records;
all 12 sampled records passed the existing schema mappers. This verifies the
observed samples, not every historical record or application sync.

## Integration sequence

1. Install a **web OAuth client** JSON into a private, ignored environment
   script. Validate its shape and registered redirect without claiming Google has
   accepted it. Never accept a Gmail password, API key, or service-account key as
   delegated patient authorization.
2. Correct the existing provider boundary against current official Google Health
   v4 documentation. Add explicit reconciled reads with a fixed Google-wearables
   source family, bounded pagination, and generated half-open UTC filters.
3. Supply a standalone loopback authorization and one-day read-only diagnostic.
   The account holder completes consent in their system browser. Verify health
   identity, then read and normalize steps, raw heart rate, and sleep. Report
   counts and controlled errors, never token values, health values, or account
   identifiers. Do not write observations into Fieldwork's demo database.
4. Use the authorized response to verify schema assumptions before wiring durable
   application sync. Authorization, endpoint access, and populated samples from
   all three streams are verified. Production publication also needs a reviewed real consent path:
   current accounts, seeded studies, and consent text are explicitly synthetic.
   Participant research under either account model also needs the applicable
   review-board approval/waiver and Google's health-research attestation. These
   requirements do not block preparation or the operator's own account diagnostic.

The first three steps are authorized preparation and can be implemented without
access to the operator's secrets. They do not constitute completed live sync.

## Credential installation

`scripts/google-health-credentials.py` uses the Python standard library. `check`
validates a supplied JSON without writing; `install` writes only
`.local/google-health/environment.sh`, mode 0600, beneath mode-0700 directories.
Writes are atomic; replacing an existing configuration requires `--replace`.
Output paths cannot traverse symbolic links or replace nonregular/hardlinked
files. Secret values are shell-quoted as data, never executable code. Errors are
controlled and contain no JSON fragments. Input is bounded to 64 KiB.

The environment contains the client ID, client secret, and registered redirect.
It does not enable live collection or overwrite the operator's `.env`.
Settings represents the secret with Pydantic `SecretStr`.
Default diagnostic redirect: `http://127.0.0.1:8765/oauth/callback`.
Application OAuth will use a separately registered application callback later.

## Provider mapping

Preserve recorded instants and independent observed offsets. A valid steps record
with an omitted count is a recorded zero; absent records remain absent. Raw HR
is integral and must not be confused with fractional rollup summaries. Accept
documented integer representations and whole-second protobuf Durations without
silently truncating fractions. Empty final page tokens end pagination; repeated
tokens fail with a controlled error. Empty response objects are legitimate empty
results. Reconciled `dataPointName` supplies private source identity.

Read filters use `steps.interval.start_time`,
`heart_rate.sample_time.physical_time`, and `sleep.interval.end_time`, with quoted
UTC timestamps and `[start, end)` bounds. The diagnostic window is a UTC day,
explicitly not an authoritative Fitbit civil-day dashboard total.

Unknown sleep type remains explicitly unsupported rather than being invented as
CLASSIC. The app's existing 36-hour interval limit remains an application limit.
Report these gaps in the diagnostic. Do not silently discard incompatible records
and report a successful complete import.

## Isolated OAuth diagnostic

Use Google's OAuth client libraries (`google-auth-oauthlib` / `google-auth`) for
authorization and token exchange, as required by the Google Health migration
guide; do not hand-roll the OAuth exchange. The loopback listener accepts only a literal loopback callback, on the configured
path, with a random single-use expiring state and PKCE challenge/verifier. Do not
log callback query strings, codes, tokens, or response bodies. The browser result
page contains static text only with no-store and no-referrer headers. Enforce a
bounded wait, bounded HTTP responses, fixed Google endpoints, timeouts, and no
redirect following for authenticated requests. Suppress transport exception text
that could echo request credentials. Stop the listener on success, cancellation
with the current valid state, explicit local cancellation, timeout, or fatal
listener failure. Reject stale or malformed callbacks with a static private
response while continuing to wait for the current valid callback under the same
absolute deadline; rejected requests must not terminate or prolong the attempt.
Tokens remain in memory for this diagnostic only.

Request only read scopes for activity, health measurements, and sleep. A partial
grant is reported per metric; never claim the declined stream was checked. Call
`GET /v4/users/me/identity` and require a linked `healthUserId` before checking data.
An empty day proves endpoint accessibility but does not prove observed schema
compatibility. Report those independently. No raw participant data is printed or
saved in repository artifacts. No Gmail APIs or email-content scopes are needed.

## Application follow-through

Once a real account has verified the contract, application OAuth needs session-bound
state, server-side encrypted refresh-token storage, account-link uniqueness,
controlled reconnect/disconnect/revocation, consent checks before fetch and
publication, and rate-limited durable backfill. Repeated reconciled reads need
window snapshot replacement and deletion handling; appending snapshots can double
count or retain superseded observations. Daily device totals must be distinguished
from sums of available raw observations. These are explicit subsequent integration
requirements, not features enabled by the credential installer.

## Patient accounts

Keep staff role, coded study participant, Fieldwork login, external health identity,
and study consent separate. Recommend participant-owned personal Google Accounts
with assisted setup at the visit. Google documents study-specific research demo
accounts when personal accounts cannot be used, with an application and IRB
approval/waiver. Their per-study client IDs affect future OAuth client selection;
do not hard-code a single global client into permanent participant identity.
No bulk consumer-Gmail automation or account creation is part of this work.

## Verification and sources

Use fake credentials for subprocess secret-leak, shell-injection, permissions,
and validation tests; controlled HTTP responses for mapper, OAuth, identity,
scope-denial, pagination, time-boundary, and safe-error tests. Preserve existing
synthetic behavior and its production guard. Independent Astra review follows
Terra implementation. Only an actual authorized request establishes live access.

Sources checked October 3, 2026:

- https://developers.google.com/health/setup
- https://developers.google.com/health/scopes
- https://developers.google.com/health/reference/rest/v4/users/getIdentity
- https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile
- https://developers.google.com/health/data-presence-and-true-zeros
- https://developers.google.com/health/filters
- https://developers.google.com/health/data-management
- https://developers.google.com/health/demo-accounts
- https://developers.google.com/identity/protocols/oauth2/web-server
- https://developers.google.com/health/migration/data-access
