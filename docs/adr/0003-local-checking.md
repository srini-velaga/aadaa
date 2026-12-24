# 0003 · Local checking demo

RKI-6 completes the local read path described in the
[architecture](https://app.notion.com/p/43f2f46622bb8125adc0e1c1861f9363)
and [ADR 0002](0002-money-and-ownership.md).

The API imports the packaged database adapter. GET /v1/demo/checking uses
a loopback connection and a separately provisioned SELECT-only login.
The backend fixes the owner to the demo UUID, sets transaction-local RLS
context and selects only synthetic checking account 101. Request headers
and query parameters cannot choose a different owner. Keep this route
local. RKI-5 owns verified identities for private data.

A successful null response means the account is absent. A present account
can have no observation or a latest observation with a null amount. Both
render as unavailable. Return the latest timestamp when known and preserve
the decimal amount as a string, including zero. Missing configuration or a
database failure returns 503. The server-rendered overview uses the generated
client on every request and both layers disable response caching.

To disable the demo, remove DEMO_DB_PASSWORD from the local environment
and restart. To roll back, revert the PR and run make setup. On the disposable
database an administrator can revoke SELECT on every table from
finance_demo_reader and drop that role. No schema downgrade is needed.

```sql
REVOKE SELECT ON ALL TABLES IN SCHEMA public FROM finance_demo_reader;
DROP ROLE finance_demo_reader;
```
