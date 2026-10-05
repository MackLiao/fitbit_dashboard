# Security boundaries

Fieldwork includes a local synthetic demonstration and an opt-in Google integration. Its controls are
implemented application boundaries, not a statement of clinical, regulatory,
or institutional approval.

## Identity and authorization

Accounts are invitation-only and use email/password authentication. Passwords
are Argon2 hashes. Sessions are opaque random cookies whose server-side tokens
are hashed. State-changing browser requests require CSRF validation and an
allowed Origin. Logout revokes the actual session and clears the browser cookie
only after a complete response is handled.

Membership is study-scoped. Researchers see coded participant identifiers and
need active study membership plus an eligible, consenting, actively sharing
enrollment for the requested study. An administrator membership does not confer
health-data access. Patient data remains patient-owned after study withdrawal;
research access and a previously authorized export download are denied when the
relevant authorization is revoked.

Invitation tokens are one-time local links. The interface scrubs an accepted
token from browser history. The Caddy configuration uses `Referrer-Policy:
no-referrer` and discards request logs, so the reverse proxy does not retain
invitation query strings.

## Private data and backups

Raw uploads, retained source observations, normalized partitions, and generated
exports live under an application-owned private root rather than the repository.
The native launcher creates its local roots and runtime metadata with private
permissions and rejects symbolic-link paths. Its process manager records and
revalidates PID, start time, command, working directory, and PostgreSQL data
directory before it sends a signal.

The backup helper inventories every private file, rejects symlinks and escaping
paths, records SHA-256 digests and modes, and validates all hashes before restore
creates a database or storage target. It checks all stored-file reference
families, including retained source candidates and exports. See
[Operations](OPERATIONS.md#backup-and-restore) for the exact recovery boundary.

## Credentials and diagnostics

Do not put database or administrator passwords in command-line arguments. Native
administrator bootstrap reads an interactive prompt, protected stdin, or a
protected environment variable. The lab package uses Docker secrets, stages
libpq pgpass data in a private runtime directory, and reads the administrator
password through stdin. It has distinct application and restore database roles.

Configuration validation hides input values so a misconfigured database URL is
not echoed through startup diagnostics. Readiness and operational errors use
safe messages and do not include database credentials, filesystem roots, tokens,
or process arguments.

## Browser and deployment headers

The lab Caddy configuration enforces same-origin HTTPS, `Secure` cookies,
HSTS, `X-Content-Type-Options: nosniff`, a restrictive permissions policy,
`no-referrer`, and a content security policy. The CSP permits scripts only from
self. It permits `style-src 'unsafe-inline'` because the existing React sleep
geometry uses style attributes; removing that allowance would break the rendered
measurement view. Caddy has no access log output.

Production configuration rejects demo mode, insecure cookies, non-HTTPS allowed
origins, the default local database URL, and incomplete Google OAuth/encryption
configuration. Real Google collection cannot run in demo mode.

## Limits and required lab work

The synthetic consent record is not institutional consent or study approval. No
email delivery service, SSO, or real Google Takeout support exists in this build.
Google linking stores only encrypted refresh credentials; access tokens remain in
memory. The encryption key must be preserved outside database backups. A connected
health identity is privately reserved to one participant even after disconnect.
The app checks versioned lab-supplied consent before real collection and checks
current consent separately for each researcher study. Google callbacks are bound
to a one-time state, PKCE verifier, session and connection generation, and redirect
to a clean application URL without exposing tokens. The default server commands
and Caddy configuration suppress access logs, including callback query strings. The application makes no
clinical or compliance claim.

Before real-participant use, establish approved consent and withdrawal workflows,
retention and deletion rules, identity/SSO policy, incident response, credential
management, a reviewed provider integration, a tested deployment, and recovery
ownership. The two optional browser access changes rejected by automatic approval
review remain unexecuted; their status is recorded in [Handoff](HANDOFF.md) and
[Validation](VALIDATION.md).
