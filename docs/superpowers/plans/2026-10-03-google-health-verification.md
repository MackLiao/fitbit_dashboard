# Google Health Verification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox syntax for tracking.

**Goal:** Give the operator safe credential loading and an isolated real-account
schema probe, correct the provider adapter, and document the supported patient
account routes.

**Architecture:** A standalone credential installer writes private shell exports.
A backend diagnostic reuses the corrected provider mapper after interactive OAuth;
it never publishes observations into the demo. Live application collection remains
disabled until the real-account contract and enrollment requirements are verified.

**Tech Stack:** Python 3.11, existing httpx/Pydantic, Google OAuth client libraries,
FastAPI project tests, Google Health v4 REST, loopback OAuth state and PKCE.

## Task 1: Credential installer

- [x] Write failing subprocess tests for valid web client, wrong credential type,
  missing/mismatched redirect, shell metacharacters, secret-free output, permissions,
  refusal to replace, and symlink/hardlink output rejection.
- [x] Add `scripts/google-health-credentials.py` with `check JSON_PATH` and
  `install JSON_PATH`, optional `--redirect-uri`, and explicit `--replace`.
- [x] Add optional `google_oauth_client_id`, `google_oauth_client_secret: SecretStr`,
  and `google_oauth_redirect_uri` settings without changing live capability.
- [x] Document exact console and shell steps in `docs/GOOGLE_HEALTH_SETUP.md`.
- [x] Run focused tests and Ruff; obtain specification then quality review.

Task 1 verified: 28 credential tests, four existing provider tests, and two
Settings regression tests pass (34 total). Explicit backend Ruff configuration
passes lint and formatting. Independent specification and quality reviews approved.

## Task 2: Current schema boundary

- [x] Add fixtures that fail on omitted zero-step count and empty final page token.
- [x] Implement true-zero semantics and repeated-token detection in `app/providers.py`.
- [x] Add `reconcile_data_points` with the documented endpoint, source family,
  bounded response/page sizes, and stable `dataPointName` identity.
- [x] Add a validated UTC filter builder for the three supported raw data types.
- [x] Test empty response, pagination limit/repetition, timezone boundaries,
  integer representations, fractional rejection, missing offsets, and unsupported
  sleep type. Preserve the distinction between raw and aggregate measurements.
- [x] Update the provider section of the data contract; review and run tests.

Task 2 verified: 51 provider tests and 28 credential tests pass (79 total).
Independent specification and quality reviews approved. JSON numeric precision
is preserved through Decimal decoding before integral-value validation. Full
backend lint passes from both repository and backend working directories.

## Task 3: One-day OAuth verification

- [x] Add `app/google_probe.py` and a small `scripts/google-health-probe.py` entry
  point. Add and lock `google-auth-oauthlib` / `google-auth`; read credentials only
  from the environment. Use the official client library for OAuth operations.
- [x] Test state binding, expiry, cancellation, bad callback, PKCE, fixed trusted
  endpoints, controlled OAuth/API errors, partial scopes, unlinked identity,
  empty day versus observed schema, and token-free results.
- [x] Implement a bounded loopback callback server and Google token exchange;
  keep tokens only in memory, stop the server deterministically, print no codes.
- [x] Request health identity then the three permitted reconciled streams for a
  selected UTC day. Reuse normalized objects; report only access/schema status
  and counts. No app database or raw-response artifact writes.
- [x] Document the exact run command and external authorization boundary. Review
  with controlled HTTP fixtures before any real test.

Task 3 verified: all 124 affected tests pass (28 credential, 51 provider, and 45
diagnostic tests), independently confirmed by the parent and specification reviewer.
Backend and targeted script lint, touched-file formatting, dependency lock check,
and diff check pass. Independent specification and quality reviews approved. These
are fixture-based checks; they do not establish live Google authorization or data
access. The broad database suite was not run because no isolated test database was
configured for this stage.

## Task 4: Integration, real verification, and account guidance

- [x] Run the existing backend/provider tests and project formatting checks against
  the final patch; run broader regression only as warranted by touched behavior.
- [x] Provide a source-linked comparison and assisted enrollment recommendation.
- [x] Integrate verified preparation into the main checkout without restarting or
  reseeding the demo. Deliver working installer commands.
- [x] Validate the operator's client JSON without printing its contents and install
  private environment exports. At the operator's explicit request, the JSON was
  assembled locally from supplied client details and the verified callback.
- [x] Run live verification after the account holder completes Google authorization,
  using October 2, 2026 (the requested yesterday) as the UTC query date.
- [x] Record any still-missing client/account authorization as pending, never as
  successful validation or completed application sync.

The reviewed diagnostic is integrated into the main checkout at `33280f7`, with
locked dependencies installed in its separate backend virtual environment. The
operator's private environment was loaded and a system-browser authorization was
launched for `2026-10-02`. That initial attempt ended with `callback_invalid`
without an accepted authorization callback. The successful later diagnostic is
recorded below; the application's live sync remains disabled.

## Callback recovery correction, October 4

The operator completed Google consent using an older authorization link after a
new diagnostic had started. Its state did not match the current listener. The
listener correctly rejected that callback, but incorrectly terminated the current
attempt as well; the subsequent browser could no longer connect. No returned code
was exchanged and no health records were read. Retain state/PKCE validation and
the absolute deadline; do not accept, replay, persist, or publish obsolete callback
codes. Reject malformed or stale requests with a static private response, then
continue waiting for the current valid callback. A cancellation carrying the
current valid state, explicit local cancellation, deadline, or successful callback
still terminates the attempt. Browser text should direct users to the latest link.

- [x] Add failing regression coverage for a stale callback followed by the current
  valid callback, unrelated requests, and rejection without extending the deadline.
- [x] Apply the narrow callback-recovery fix and update the diagnostic setup guide.
  Preserve all token, scope, identity, state, PKCE, and read-only boundaries.
- [x] Obtain Terra implementation plus Astra specification and quality reviews,
  run focused tests/lint, and integrate into the main checkout.
- [x] Start one fresh manual-link attempt with a 15-minute callback window. Share
  only that current link; keep it running while the operator completes consent.

Terra established eight failing recovery cases before the fix. All 49 diagnostic
tests now pass, independently verified by the parent and specification reviewer.
Lint, touched-file formatting, and diff checks pass. Both Astra reviews approved.
Only synthetic fixtures and localhost sockets were used for these checks.

## Live diagnostic result, October 4

After integrating the callback fix at `5acbd5e`, the operator completed a fresh
authorization. Google accepted the token exchange, returned a linked health
identity, and granted all three requested read scopes. Reconciled steps,
heart-rate, and sleep endpoints were accessible for the `2026-10-02` UTC window;
each returned zero records (`endpoint_accessible_empty`). The diagnostic returned
exit status 2 / partial, as designed for an empty day. This verifies client
credentials, authorization, linked identity, and endpoint access. It does not
verify the schema of populated records or establish that other dates are empty.
No tokens or raw responses were retained or observations published to the app.
Because the operator did not know a populated date, a subsequent bounded search
was implemented and reviewed at `d986094`. Fresh authorization completed on
October 4 Pacific time (October 5 UTC). The linked identity and all three scopes
were verified, and all three Google-wearables streams returned populated samples:
two steps records, five heart-rate records, and five sleep records. All 12 passed
the current schema mappers; the search returned exit status 0 / complete.
This is sample verification, not a complete historical import or proof of the
newest available date. No raw responses, health values, account identifiers,
sampled dates, or tokens are stored in these repository notes. No observations
were published into the application.

## Application integration follow-through (reviewed, not implemented)

The standalone diagnostic does not activate application sync. A source audit
identified the following next patches; a successful diagnostic should inform
their fixtures before activation:

1. Add encrypted OAuth grants and expiring, single-use authorization state bound
   to the current session and participant. Store actual granted scopes, credential
   generation, client reference, and a unique private health-identity fingerprint.
   `SourceConnection.private_config` is plain JSON, and `SecretStr` does not
   encrypt database values. Keep encryption keys separate from database backups.
2. Extend publication with complete-window replacement, including successful empty
   results. Current metric and sleep publication replace incoming keys only and
   return immediately for empty input; this would retain deleted provider data.
   Fence snapshots by connection, generation, metric, query window, and fetch order.
   Failed or ungranted streams must preserve prior data. Rebuild affected dates
   atomically while retaining immutable historical revisions and export lineage.
3. Add a typed Google worker result alongside synthetic ZIP ingestion. Version
   private provider payloads and scope raw deduplication by connection/generation/
   window. Preserve authorization checks, leases, retry handling, and publication
   fencing. Add bounded backfill, lease heartbeats during paging, refresh
   coordination, and a durable cursor advanced after successful publication.
4. Add versioned real study consent and an explicit real-collection predicate.
   Existing enrollment/withdrawal/sharing checks are reusable, but they currently
   accept demonstration consent. Preserve the documented any-active-study
   collection behavior for personal accounts; provisioned study accounts need
   separately scoped client/grant selection.
5. Extend disconnect/reconnect with credential invalidation, safe revocation, and
   generation fencing. Update provider capability endpoints and the existing
   Contribute page, which currently filters for mock connections. Existing charts
   and research queries can consume correctly published normalized observations.
   Available raw-step sums remain distinct from authoritative Fitbit daily totals.
6. Add migrations and integration tests for token/state/identity, consent,
   snapshots/cursors, concurrent linking and refresh, disconnect during fetch,
   empty-window deletion, changed timestamps, scope loss, and partial-fetch rollback.
   Update the schema expectations in `app/api/health.py` and `scripts/backup.py`.

Launch still requires the lab's approved consent/version and collection/retention
policy, deployment callback and key custody, and final backfill dates. Those inputs
do not prevent code preparation. The operator-supplied client was reconstructed
locally at their explicit request, validated, and installed privately. Client
authorization, real endpoint access, and the observed populated-record schemas
are now verified. Application sync is still pending.
