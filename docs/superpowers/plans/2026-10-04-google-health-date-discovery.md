# Bounded Google Health date discovery

The operator does not know a day with Fitbit records and has asked us to search
and verify. The prior live authorization succeeded, but the selected UTC day was
empty. Its memory-only token has expired with the process. This task reuses the
reviewed OAuth diagnostic and its same three read scopes, without application
publication or persistent token/data storage.

## Authorized approach

- Add an isolated `discover_google_health_dates` function accepting an existing
  in-memory grant and explicit inclusive-start/exclusive-end UTC dates. Limit the
  range to 1,096 days. The live search will cover the preceding three years through
  the current UTC day.
- Verify scope and linked identity before requesting the fixed reconciled steps,
  heart-rate, and sleep endpoints with `google-wearables` only. Use the existing
  filter builder. Do not add scopes or expand to other source families.
- Request at most five records per page, at most five pages per stream, stopping
  at the first nonempty page. Empty intermediate pages must be followed, and a
  repeated token or exhausted budget means incomplete, never empty. There is no
  need to fetch every intraday record across three years. Do not claim the found
  date is the latest date: reconciliation ordering is not guaranteed here.
- Bound decoded response bytes (1 MiB), page tokens (8 KiB), request timeouts,
  and total request count. Fixed trusted URLs, HTTP 200 only, no redirects,
  `trust_env=False`, and suppressed sensitive transport logs. Honor grant expiry.
- Validate returned samples with the existing mappers. Derive UTC sample dates
  from steps start, heart-rate sample instant, and sleep end; ensure those
  instants fall inside the requested half-open range. Distinguish records found
  but incompatible from no records found. Numeric JSON parsing preserves Decimal.
- Output only range, source family, identity/access statuses, sampled-record
  count, distinct found dates, and static schema/search outcome codes. No values,
  identifiers, raw payloads, tokens, exception details, or claim of a full import.
  Empty means no reconciled wearable records returned within this searched range.
- Keep one fresh OAuth attempt alive for 15 minutes and give the operator its
  manual sign-in link. Run discovery and sample verification in that process.

## Implementation and verification

Terra max implements the isolated discovery module and fake-transport tests in
the existing fresh-build worktree. Cover populated/empty streams, empty-page
continuation, repeated/excess/malformed pagination, scope/identity gating, expiry,
HTTP failures/redirects, response bounds, outside-range records, incompatible
schema, and safe output. Do not read private credentials or call Google in tests.
Astra xhigh reviews specification and quality. Run the affected probe/provider/
discovery tests and Ruff. Integrate the reviewed change, then start the live
read-only attempt using the private root credential environment.

References checked October 4, 2026:
- https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile
- https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list
- https://developers.google.com/health/filters

## Implementation verification

Completed October 4, 2026 (Pacific time). Terra supplied the initial module and
happy-path test. The main agent completed edge-case coverage and corrections
after the implementer hit repeated model-capacity failures. Independent Astra
specification and quality reviews both approved the final change.

- 169 affected tests passed: date discovery, OAuth probe, provider mapping, and
  credential installer. Socket tests used localhost and fake credentials.
- The 41 discovery tests passed again after the final HTTP-status guard change.
- Ruff lint, formatting, and diff checks passed.

## Live search verification

After fresh account authorization, the live search completed on October 4
Pacific time (October 5 UTC) with exit status 0. Google returned a linked health
identity and granted all three read scopes. Reconciled Google-wearables samples
were found and validated for steps (two records), heart rate (five records), and
sleep (five records). This establishes compatibility for the 12 sampled records;
it is not an exhaustive import or a claim about the newest available dates.
The process exited and discarded its in-memory grant. No raw response, health
value, identifier, sampled date, or token was saved to these repository notes,
and no application data was published. A prior Google consent-page 400 was
followed by successful authorization; its specific cause was not established.
