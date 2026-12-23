# 0002 — Money, observed balances and owner isolation

Proposed in [RKI-4](https://linear.app/rkive15/issue/RKI-4) for the
[local demo architecture](https://app.notion.com/p/43f2f46622bb8125adc0e1c1861f9363).

## Money and coverage

Keep finite Decimal amounts in Python and unconstrained NUMERIC in PostgreSQL
to preserve source precision. Construct amounts from decimal strings and
serialize them as strings at the API boundary. Round only for display or an
explicit settlement rule. Addition and subtraction require matching currencies.
The initial ISO 4217 allowlist is AUD, CAD, CHF, CNY, EUR, GBP, HKD, INR, JPY,
KWD, MXN, NZD, SGD and USD. Extend the domain set and database check together
in a new migration. No exchange rates are assumed.

Checking and savings use signed asset balances, including overdrafts. A card
stores positive debt and negative credit. Negate the card balance exactly once
for net worth. The demo owner's known USD subtotal is 4285.50 + 0.00 − 642.18
= 3643.32, with one unavailable account. The second owner's −5.20 card balance
contributes +5.20 USD. Its EUR account is excluded and reported separately.

Use one latest snapshot per account. Reject duplicate accounts or mixed owners.
An absent observation or a null amount means unknown. Never substitute a stale
value for a later missing one. A measured zero counts toward coverage. Report
the IDs of unavailable and non-USD balances alongside the subtotal. With no
known USD balances the total is unknown.

## Database boundary

Keep SQLAlchemy and the single Alembic history in database/. Owner UUIDs are
independent of future authentication subjects. Account IDs are unique within
an owner. Each observation uses a timezone-aware instant and references the
account's owner, ID and currency together. The primary key permits one
observation per account and instant. Future child tables must carry owner
identity in their foreign keys too.

Enable and force PostgreSQL row-level security for reads and writes. Use
`database.connection.owner_transaction` on a dedicated non-owner login
without superuser, BYPASSRLS, DDL or elevated role memberships. Provision
logins separately from migrations. Grant only SELECT on the required tables
for the RKI-6 read-only demo. The integration suite grants additional DML
to test policy enforcement. Never use the Compose admin login for serving data.

The backend selects the trusted demo UUID for RKI-6 and resolves a verified
subject for RKI-5. Never take the owner from request data. PostgreSQL trusts
the backend to set this context, so clients must never have direct SQL access.
The transaction-local setting clears on commit or rollback. Missing context
exposes no rows. The pool test exercises both owners on one backend connection.

RKI-6 will package the adapter for API consumption and return the seeded
checking balance and observation time. RKI-5 owns login provisioning and
verified identity mapping. RKI-7 adapters must normalize source signs and
preserve missing values and currencies before constructing domain snapshots.
