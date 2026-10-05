# Google application integration

Implement directly in the main checkout, as requested. Personal Google/Fitbit
accounts are the default; the dashboard account remains independent. Existing
synthetic demonstrations and uploaded fixtures retain their current boundaries.

1. Add versioned study consent with a snapshot of the accepted text. Real
   collection requires a current, non-demo document, eligible active enrollment,
   enabled sharing, active study and active account.
2. Add encrypted Google refresh grants and expiring, single-use OAuth attempts
   bound to the dashboard session, participant and connection generation. Keep
   provider identity private and unique. Use PKCE and the actual granted scopes.
3. Implement bounded daily Google sync, durable backfill progress, refresh,
   pagination heartbeats, disconnect fencing and transactional publication.
   Replace successful windows completely, including empty snapshots/deletions;
   preserve immutable revisions and data from other sources.
4. Add patient connection, scope/progress and consent controls using existing
   Carbon components; let administrators supply the study document.
5. Verify with isolated PostgreSQL tests, HTTP transport fixtures, frontend
   tests/typecheck/build and existing regressions. Update deployment configuration
   and document the exact callback and remaining live authorization step.

No real data will be linked to public demo accounts, no existing demo database
will be reseeded, and no institutional consent wording will be invented. Local
code verification is distinct from live application authorization and deployment.

Implementation and local verification completed. See `docs/VALIDATION.md` for
executed checks and `docs/GOOGLE_HEALTH_SETUP.md` for the remaining live activation
steps. The existing native demonstration was not migrated, reseeded or restarted.
