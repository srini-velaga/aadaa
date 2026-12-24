# 0004 · Verified sessions and private accounts

Proposed for [RKI-5](https://linear.app/rkive15/issue/RKI-5) under the
[architecture baseline](https://app.notion.com/p/43f2f46622bb8125adc0e1c1861f9363).

## Trust boundary

The browser obtains a Supabase session, completes MFA and sends only the
access token as a Bearer credential. FastAPI pins one project's ES256 public
JWK and issuer. Require an authenticated, non-anonymous user, a valid token
and AAL2 even for reads. AAL1 returns 403 so the caller can complete the
Supabase challenge and retry with a new token. The backend never receives
refresh tokens. Never log authorization headers.

Check the session ID and subject together on every account request against
the same project's Auth database. A restricted view checks email confirmation,
deletion, bans and session expiry. This adds a database read but makes
[Supabase sign-out](https://supabase.com/docs/guides/auth/sessions) effective
on subsequent requests even before JWT expiry. POST /v1/auth/sign-out requests
local-scope logout with the caller's token, including during MFA. The client
must clear tokens and private state and handle failed revocation explicitly.
An in-flight request can finish after logout.

GET /v1/accounts, GET /v1/accounts/{id} and PATCH /v1/accounts/{id} use the
same transaction for identity lookup and account access. Only manual names
are editable. A foreign ID looks absent.

## MFA assurance and fresh authentication

[Linear RKI-5](https://linear.app/rkive15/issue/RKI-5) asks which actions
need fresh authentication. The [master spec](https://app.notion.com/p/43f2f46622bb8125adc0e1c1861f9363)
requires Supabase Auth and MFA under Security and explicitly calls for fresh
authentication for export and deletion under API contracts.

**Assurance** describes how the session was authenticated. We chose AAL2 for
all private account access because even a list of account names is sensitive.
**Freshness** describes when the user last proved their identity. AAL2 does
not establish that time. A newly issued or refreshed JWT can carry an older
session's assurance. Neither its issuance time nor its remaining lifetime
proves recent user interaction.

| Action | Policy | Reason |
| --- | --- | --- |
| List, view or rename a manual account, or view a provider account | Require an active verified AAL2 session. No additional challenge per request. | These routine actions need privacy protection. Renames are reversible. |
| Sign out of this session | Accept a valid access token at AAL1 or AAL2 without reauthentication. | A user must be able to end an incomplete MFA flow. |
| Future `POST /v1/me/export` and `DELETE /v1/me` | Require active AAL2 plus fresh authentication before queuing the job. | Export discloses the entire dataset and deletion can be irreversible. |

For those future actions, use a new MFA challenge for each operation by
default. The server must verify successful completion for the same subject,
session and intended action and consume the proof once. Deny or re-challenge
when proof is missing or stale. This is a design decision only. RKI-5 adds
neither endpoint nor a freshness check to routine requests.

**Open product decision.** The spec does not set a maximum proof age or
authorize a grace period for reusing a challenge. Decide the timeout before
implementing these operations. Until then, assume no reuse. Factor management
is outside these API contracts and this issue.

## Local verification and provisioning

Run `make doctor setup`, `make check` and `make check-database`. The latter
builds synthetic Auth tables in disposable PostgreSQL, tests 0001 → 0002 →
0001 → 0002, exercises two owners on one connection and simulates logout.
No hosted account is needed. The demo remains on its separate read-only
login. Never point demo credentials at a private database.

For a separate local Auth-compatible database, apply the latest revision and run
`uv run --no-sync --env-file .env python -m database.provision_private`
once as a local administrator with a distinct PRIVATE_DB_PASSWORD. The
provisioner requires auth.users and auth.sessions. An administrator assigns
each invited (issuer, subject UUID) to a unique non-demo owner in identities.
No automatic enrollment. Keep provisioning credentials out of the API.
Only the backend may set transaction-local identity and owner settings.

The private adapter uses loopback unless POSTGRES_HOST is set, with POSTGRES_PORT,
POSTGRES_DB and PRIVATE_DB_PASSWORD. Configure SUPABASE_ISSUER (project HTTPS URL ending
in /auth/v1), SUPABASE_PUBLIC_JWK (one public ES256 JWK with kid) and
SUPABASE_PUBLISHABLE_KEY for sign-out. Leave these unset for demo use.
Replace the pin and restart on key rotation. Other signing keys fail closed.
Before hosted use verify Auth schema compatibility, project-specific grants,
key rotation, TLS, timeout policy and real MFA/logout behavior in staging.

## Rollback

Stop private traffic and preserve invitation mappings before downgrading.
On a disposable instance drop finance_auth.active_session, then finance_auth,
revoke the account, balance and identity grants and drop finance_private. Run
`make db-rollback` at 0002, revert the change and run `make setup`.
Downgrade removes identity mappings and leaves owners and accounts intact.
