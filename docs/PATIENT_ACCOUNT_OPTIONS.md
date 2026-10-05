# Patient accounts and assisted enrollment

Research checked October 3, 2026. This is a proposed enrollment design; no Google
accounts have been created and no study memberships have been changed.

## Recommended approach

Use the participant's personal Google Account by default. Keep the in-person
appointment as assisted enrollment: the researcher prepares the study invitation,
the participant signs into Google privately, and both confirm that the correct
device/account is connected. The researcher does not need the Google password.

Google recommends personal accounts for research participants and documents a
study-specific account provisioning program when they cannot use one. The program
is called **demo accounts**; these are Google accounts for research, distinct from
Fieldwork's synthetic demonstration accounts and data.
[Official research account guidance](https://developers.google.com/health/demo-accounts).

| Approach | Fit for this project | Main tradeoff |
| --- | --- | --- |
| Existing personal Google Account | Recommended default | Participant controls recovery and can revoke access. |
| Dedicated personal Google Account, created with assistance | Individual fallback | Normal signup verification still applies; a second account creates extra recovery work. |
| Google-provisioned research demo accounts | Preferred bulk alternative, subject to approval | Study-specific client/request, application and IRB approval/waiver; special recovery and renewal requirements. |
| Google Workspace account provisioning | Unsuitable | Google Health explicitly excludes Workspace accounts. |

Google can provision research accounts for an approved study. Each study using
these accounts needs its own OAuth client ID and request. Accounts expire after six months, with extensions
available in six-month increments through study completion plus one month. Password
resets go through Google Health API Support, rather than normal consumer recovery.
Participants still authorize API access individually. Confirm eligibility and lead
time with support before relying on this route. Google currently says it is not
onboarding new API projects; an enabled API does not itself establish eligibility
for this account program.
[Program details and request links](https://developers.google.com/health/demo-accounts).

Google Accounts do not require Gmail addresses: an individual can register using
an existing non-Gmail address. That avoids creating an additional inbox, but does
not exempt signup from verification. Google publishes phone-verification limits
without promising a fixed per-phone quota. Do not base a 100-participant workflow
on repeated ordinary Gmail creation.
[Account creation](https://support.google.com/accounts/answer/27441?hl=en),
[verification limits](https://support.google.com/accounts/answer/114129?hl=en).

Workspace's bulk provisioning tools create managed organizational accounts, not
supported personal Fitbit accounts. Cloud Identity is also a managed account
system; its suitability for Google Health has not been established. It should
not be proposed as a verified workaround.
[Google Health account eligibility](https://support.google.com/googlehealth/answer/14237024?hl=en),
[Google identity types](https://docs.cloud.google.com/architecture/identity/overview-google-authentication).

## Proposed visit workflow

1. Authorized staff create a coded participant enrollment and a one-time invitation.
2. Record the study's actual consent document/version independently of Google access.
3. The participant accepts their Fieldwork invitation and signs into their own
   account. Assisted setup can happen on their phone or a private browser session.
4. They sign into the Google Health mobile app, confirm their profile, pair the
   intended device, and synchronize it. Provisioned research accounts start with
   shared profile defaults; correct height, weight, gender, and birth year.
5. From Fieldwork, they choose Connect Google Health and approve the desired read
   permissions on Google's page. Declined permissions remain unavailable.
6. Fieldwork verifies the linked health identity and asks the participant to confirm
   the connection. This catches accidental use of the researcher's Google session.
7. Staff see enrollment and collection status through their study permissions;
   patient health records remain associated with the coded participant.

Google requires a linked mobile-app health profile before authorization and a
`users.getIdentity` check afterward. A successful Google login alone does not prove
that the account contains Fitbit/Google Health data.
[Google Health setup](https://developers.google.com/health/setup).

## Application implications

- Preserve distinct identities for staff roles, Fieldwork login, study participant
  code, and the private external health connection. Do not use an email address as
  the permanent health-data key or grant staff permissions through Google linking.
- Bind Google authorization to the authenticated participant and a one-time state;
  researchers cannot silently connect an account on the participant's behalf.
- Store delegated tokens securely server-side, not Google passwords. Patient
  reconnection must not create a duplicate participant or a new longitudinal history.
- Keep study consent and Google scope grants separate. Withdrawal stops authorized
  study collection; retention of existing records follows the disclosed study policy.
- If research demo accounts are selected, make OAuth client selection study-aware.
  Reusing one client across multiple such studies would not satisfy the program's
  requirement. The accounts must not be repurposed for other studies.
- Plan account renewal and support-assisted recovery before enrolling participants
  into a multi-year study. Device reassignment must not reuse a former patient's
  account or history. Export required research-account data before expiration.

Fieldwork now implements personal Google/Fitbit connections alongside separate
dashboard accounts, coded participants, study-scoped access and versioned
lab-supplied consent. The lab must supply its actual approved document before
real collection. Assisted enrollment uses the normal invitation flow; staff do
not collect Google passwords or silently authorize for participants.

For participant research, both account paths require the applicable review-board
approval or waiver and Google's health-research attestation; Google OAuth consent
does not replace study consent. This is separate from an operator authorizing a
read-only diagnostic of their own account.
[Google Health research policy](https://developers.google.com/health/policies/health-api-user-data-and-research-policy).

## Decisions for the lab

The suggested default is **personal accounts with assisted onboarding**, while
applying for Google's study-account program for participants who need it. Confirm
whether dedicated accounts are required by the study protocol, who handles account
recovery, and whether more than one study will use provisioned accounts. No account
creation or application submission is performed by this document.
