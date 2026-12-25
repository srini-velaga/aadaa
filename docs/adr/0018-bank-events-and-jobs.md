# 0018 · Bank events, refresh jobs and the private worker

Proposed for [RKI-10](https://linear.app/rkive15/issue/RKI-10). Plaid tells us when
something changed, and a private worker then runs the refresh from
[0017](0017-balance-snapshots.md). [RKI-91](https://linear.app/rkive15/issue/RKI-91)
added the [hosting](#hosting), and both apps run in the private environment since
2026-12-25. Tests build them with generated keys, the mock provider and a stand-in for
Cloud Tasks.
[0021](0021-linking-a-bank.md) builds them with Plaid.

```text
Plaid → receiver (public) → job and outbox entry in PostgreSQL
Cloud Scheduler → worker (private): sweep → Cloud Tasks → worker: refresh → Plaid
```

## Accepting an event

`finance_api.webhooks` follows Plaid's
[verification steps](https://plaid.com/docs/api/webhooks/webhook-verification/): an ES256
signature by a key that Plaid confirms, at most five minutes old, over exactly the body
that arrived.

| Webhook | Answer | Work |
| --- | --- | --- |
| Not signed by Plaid, changed, or too old | 401. Plaid does not repeat it | None |
| The key cannot be looked up, or the database is down | 503. Plaid [repeats it for up to a day](https://plaid.com/docs/api/webhooks/#webhook-retries) | None yet |
| Verified, for an unknown connection or an event we do not use | 204 | None |
| `SYNC_UPDATES_AVAILABLE`, `ERROR`, `USER_PERMISSION_REVOKED`, `HOLDINGS: DEFAULT_UPDATE` | 204 | A refresh |
| `LOGIN_REPAIRED` | 204 | A refresh that first reopens a connection waiting for a sign-in |

An event only says which connection to look at. The refresh asks Plaid for the facts, so
the order of events does not matter. Events that arrive before a job starts share it, so
repeating a webhook causes at most one more refresh, which changes nothing.

Anyone can send a webhook that names an unknown key. Lookups are therefore limited to 10
a minute. A known key is looked up again after a day. If that fails, it stays in use for
up to a week.

**Known limit:** a new instance knows no key yet. Someone who keeps sending unknown keys
can use up its lookups, and Plaid's webhooks then get a 503. No forged event is accepted,
and the refresh every 12 hours still finds what changed. Only a lost `LOGIN_REPAIRED`
needs the owner, who has to reconnect.

**The receiver is an app of its own**, not a route in the public API. The demo cannot
expose it through a wrong setting, and the service that answers the internet holds no
access to accounts.

## Jobs and the outbox

A row in `sync_jobs` is one attempt to refresh one connection. It stays as a record. Its
first entry in `job_outbox` is stored in the same transaction, so there is never a job
without a task to start it.

| State | Meaning |
| --- | --- |
| `queued`, `running` | Open. `expected_by` says when the next step is overdue |
| `succeeded` | The connection is up to date |
| `failed` | It did not work, and the connection has another attempt planned |
| `exhausted` | A retry budget is used up. `reason` says which |
| `blocked` | The connection waits for its owner. `reason` holds the connection's state |

**The sweep is the only dispatcher.** Cloud Scheduler calls it, and it:

1. adds a job for each connection whose planned attempt is due
2. adds a task for each job that did not start or finish in time
3. sends every outbox entry that is not marked as sent, then marks it.

If it dies at any point, the next sweep continues. A task that was sent but not marked is
sent again under the same name, which Cloud Tasks
[refuses](https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks/create).

Cloud Tasks can also deliver one task twice. Tasks are numbered within a job, and a job
starts only for a higher number than the last, so a second delivery does nothing.

We considered sending the task from the receiver too, which saves up to one sweep
interval. The public service would then need permission to start the worker, and bank data
is hours old anyway.

## Retry budgets

| Failure | Budget | Then |
| --- | --- | --- |
| The provider is down | 11 attempts in about a week, from [0017](0017-balance-snapshots.md): after 15 minutes, 1, 4 and 12 hours, then daily for 6 days | `exhausted`, and the connection is paused |
| The run is killed, or its task is lost | 3 tasks for a job (`TASK_LIMIT`) | `exhausted` with `no_result`. It counts as one failed attempt of the connection |
| Our own code or database fails | Counts as a failed attempt. If even that cannot be stored, the job stays open and uses its 3 tasks | As above |
| The queue is down | No limit. Every sweep tries again | |

**The owner confirmed these limits on 2026-12-24.** A bank outage usually ends within hours, but a week also covers a long one
without asking the owner to act. The numbers are in `financial_core.connections` and
`financial_core.jobs`.

An event during an outage causes an extra attempt that does not use up the budget.

## Access

`make db-worker` runs `database.provision_worker`, which creates two logins. It holds the
statements from 0016 and 0017 as well, and the tests use these same logins.

| Login | Can |
| --- | --- |
| `finance_worker` | What 0016 and 0017 list, and read, add and update jobs. It cannot delete them |
| `finance_webhooks` | Add jobs and outbox entries. It cannot read any table |

Row security limits both to one owner at a time, as everywhere else. Two questions and one
deletion cannot be limited to one owner, so each has a function that runs with the
administrator's rights:

| Function | Used by | Returns |
| --- | --- | --- |
| `finance_sync.route` | Receiver | The owner and connection IDs for one provider ID |
| `finance_sync.owners_with_work` | Worker | The IDs of owners with something to send |
| `finance_sync.expire_imports` | Worker | Nothing. It deletes uploads past their [deadline](0014-csv-imports.md#how-long-the-uploaded-file-is-kept) |

The first two return IDs only, and no other login can call any of them. The second one also
returns owners who [asked to be deleted](0022-export-and-deletion.md). The migration does
not create them, so the demo database never has them.

## Hosting

The steps are in [Bank updates](../bank-updates.md). `infrastructure/setup-worker.sh`
creates the accounts, secrets and queue, `deploy-worker.sh` deploys both services, and
`bank-updates.sh` turns everything on or off.

**Google alone keeps callers off the worker.** The owner confirmed this on 2026-12-24. The
worker's endpoints check no credentials. Cloud Run checks two things first:

- The network. With `--ingress internal` it
  [accepts](https://docs.cloud.google.com/run/docs/securing/ingress) Cloud Tasks and Cloud
  Scheduler of the same project, and nothing from the internet.
- The caller. Only the account `aadaa-invoker` has `roles/run.invoker`. Project owners,
  editors and Cloud Run administrators
  [can call it as well](https://docs.cloud.google.com/run/docs/securing/managing-access), so
  nobody but the owner may have a role on the whole project.

Someone who got past both could start work that is due and would get no data back.

**Each service has its own account.** The worker can add tasks to one queue and name the
invoker account in them. The receiver can do neither, and cannot read the key that opens
bank tokens. No account has a role on the whole project. `scripts/check_worker_access.py`
compares all of this with what Google reports.

**Neither service gets the administrator's password.** `POSTGRES_USER` names the service's
own login. The receiver also gets its password as `POSTGRES_PASSWORD`, so that `/ready`
shows after a deployment whether the login works.

**The numbers belong together.** A run may take 10 minutes (`RUN_LIMIT`), which stays below
`FINISH_WITHIN`. The queue tries a task three times and is done within `START_WITHIN`, so a
retry never meets the next task. A test compares them. Cloud Run's own timeout
[only closes the connection](https://docs.cloud.google.com/run/docs/configuring/request-timeout),
so the worker ends its whole process half a minute earlier. What it had not committed is
rolled back, and the other runs in that process are tried again like any killed run.

**The switch acts in three places:** it pauses the schedule and the queue, and takes the
Plaid settings from the API. Deploying a newer version changes none of them. Events that
arrive while it is off become jobs, at most one waiting for each connection, and run later.
Only the worker carries out deletions ([0022](0022-export-and-deletion.md)) and changed
answers about possible copies ([0021](0021-linking-a-bank.md)), so these wait too. We
accept that, because the switch is for emergencies.

**The queue and the schedule are in `us-east4`,** because we could not confirm that Google
offers both in `us-east5`, where the services run. Both only send small requests.

### How long a first sync locks the ledger

A sync saves all its rows in one transaction and holds the owner's ledger lock until the
end, so the owner's own changes wait. [0016](0016-transaction-sync.md#one-writer-for-each-connection)
has the times: 20,000 transactions took 5 seconds on one computer, and should take less
than a minute of the worker's 10 when hosted.

`make check-bank-updates` measures a hosted sync, with the 240 transactions that fit into a
pretend bank of Plaid's. On 2026-12-25 it ran twice. The longest update took 3.6 and 3.1
seconds and held the lock for about 2.2. No larger hosted sync is measured yet.

## For later tickets

- **RKI-9** builds the two apps with `create_receiver` and `create_worker`. It supplies
  Plaid's transport, whose `PlaidProvider.webhook_key` is the key lookup, and the function
  that finds a connection's credential. Its connections must use the provider name
  `plaid`, and it must set the webhook address when linking.
- **RKI-9** should also check in Sandbox whether Plaid signs a repeated webhook again.
  Its documentation does not say. If it keeps the old time, repeats after five minutes are
  refused as too old, and the next planned refresh has to find the change.
- [0027](0027-failure-alerts.md) sends an email about `exhausted` jobs, long outages and
  sweeps that fail. Jobs are never deleted, about two a day for each connection plus its
  events.
- `PENDING_DISCONNECT` and `NEW_ACCOUNTS_AVAILABLE` need the owner to act, so they are
  ignored until a screen can say so.

## Rollout and rollback

Apply 0009, then run `make db-worker` once with `WORKER_DB_PASSWORD` and
`WEBHOOK_DB_PASSWORD` set. The API and the demo do not use these tables, so the hosted
demo can stay at an older revision.

To roll back, pause the schedule and the queue, run `make db-rollback` at 0009, then
revert the change and run `make setup`. Only the record of past jobs is lost. After an
upgrade, run the job statements from `database.provision_worker` again.
