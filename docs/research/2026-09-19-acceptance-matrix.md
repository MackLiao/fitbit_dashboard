# Acceptance matrix and implementation review checklist

This document defines checks to perform; unchecked items are not claims of passing. The implementation evidence is recorded separately in `docs/VALIDATION.md` at delivery.

| Boundary | Expected behavior | Verification |
| --- | --- | --- |
| Login | Password mismatch and inactive/expired sessions denied; cookies scoped and CSRF/origin checked | PostgreSQL integration tests; browser login/logout |
| Invitation | Single use, bounded lifetime, hashed token; assigns only invited role/study | Concurrent/repeated accept and expired-token tests |
| Patient | Can read only self, contribute after participation gate | Cross-patient routes/file/job denial tests |
| Researcher | Assigned active study, code-only participant responses, sharing/consent enforced | Second study and withdrawal tests for list, chart, export |
| Admin | Account/study/operations access does not imply measurement access | Admin-only clinical query denied |
| Study | Deactivated study/member revokes effective access | API and worker tests, including completed download |
| Upload | Archive is treated as untrusted data; safe private paths and bounded expansion | Traversal, symlink, oversized, duplicate-member, malformed fixture tests |
| Import | Idempotent duplicates, visible failures, atomic current data publication | Repeat upload and rollback with prior visible data retained |
| Time | UTC and observed local dates/offsets retained; missing distinct from zero | Cross-midnight and offset-change fixtures |
| Steps | Interval count is not duplicated by overlapping sources | Equivalent and conflicting interval fixtures |
| HR | Source samples preserved; chart aggregation/gaps explicit | Sample round trip and bounded plot count |
| Sleep | Revisions replace full stages, pending/unavailable differentiated | Classic, staged, pending and later revision fixtures |
| Source | Mock visibly identified; disconnect and withdrawal stop future collection | Worker tests and source UI actions |
| Worker | Claim isolation, expired lease recovery, bounded retry | Two-worker/lease and transient/permanent failure tests |
| Research query | Authorized partitions only, bounded dates/participants/points | Invalid ranges and unauthorized participant IDs |
| Export | Private background output, stable revisions, units/provenance manifest | ZIP/CSV content assertions and revoked access before download |
| Demo scale | 100 synthetic people, three years daily history, selected raw windows | Counts, source labels, measured representative query timings |
| Web UI | Real API data, coherent three-workspace navigation and action feedback | TypeScript build, meaningful component tests, browser acceptance |
| Accessibility | Labels/focus/keyboard, noncolor statuses, chart summaries, mobile layout | Browser desktop/phone and keyboard checks |
| Operations | Repeatable local startup/stop, production configuration guards | Native clean start and config tests |
| Recovery | Consistent database/private-file snapshot and isolated restore | Local backup/restore rehearsal with matching data/file digest |

## Required review focus per stage

Specification review compares actual implementation to the bounded task brief, checks omitted behaviors and scope honesty, and cites file/line evidence. It does not accept an implementer report as proof. Code-quality review is independent and runs only after specification approval, concentrating on practical security, correctness, concurrency, data loss, maintainability, and meaningful test coverage. Fix material findings and re-review before the next stage.

## Recovery design

The API and worker must be quiesced together for a consistent initial backup procedure. PostgreSQL dump and private storage copy form a single snapshot, with a manifest of version, application revision, database dump digest, and file inventory/digests. Do not call a database-only dump a complete backup. Restore into a new database and a new storage directory; migrations and runtime configuration must match the snapshot. Verify referenced partition/export files and a permitted query before considering restore successful. Production backup encryption, destination, frequency and retention are operator decisions; local tests use synthetic data only.

## Conditions that stay unverified without new inputs

- Actual Google OAuth approval and calls against a participant's live account.
- Compatibility with a real Google Takeout archive, because no representative archive exists in the session.
- Lab server TLS, networking, machine sizing, institution-specific approval and consent text.
- Full-scale native-resolution history at the upper-bound sample count.
- Container runtime behavior if no container engine becomes available locally.

These limitations must appear in the delivered README/handoff and relevant demo UI copy, not be hidden behind successful mock tests.
