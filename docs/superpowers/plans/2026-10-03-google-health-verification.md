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

- [ ] Add `app/google_probe.py` and a small `scripts/google-health-probe.py` entry
  point. Add and lock `google-auth-oauthlib` / `google-auth`; read credentials only
  from the environment. Use the official client library for OAuth operations.
- [ ] Test state binding, expiry, cancellation, bad callback, PKCE, fixed trusted
  endpoints, controlled OAuth/API errors, partial scopes, unlinked identity,
  empty day versus observed schema, and token-free results.
- [ ] Implement a bounded loopback callback server and Google token exchange;
  keep tokens only in memory, stop the server deterministically, print no codes.
- [ ] Request health identity then the three permitted reconciled streams for a
  selected UTC day. Reuse normalized objects; report only access/schema status
  and counts. No app database or raw-response artifact writes.
- [ ] Document the exact run command and external authorization boundary. Review
  with controlled HTTP fixtures before any real test.

## Task 4: Integration, real verification, and account guidance

- [ ] Run the existing backend/provider tests and project formatting checks against
  the final patch; run broader regression only as warranted by touched behavior.
- [ ] Provide a source-linked comparison and assisted enrollment recommendation.
- [ ] Integrate verified preparation into the main checkout without restarting or
  reseeding the demo. Deliver working installer commands.
- [ ] After the operator supplies the downloaded JSON, validate it without printing
  its contents. Run live verification only after the account holder authorizes it.
- [ ] Record any still-missing client/account authorization as pending, never as
  successful validation or completed application sync.
