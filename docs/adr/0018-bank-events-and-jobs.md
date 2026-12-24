# 0018 · Bank events, refresh jobs and the private worker

Proposed for [RKI-10](https://linear.app/rkive15/issue/RKI-10). Plaid tells us when
something changed, and a private worker then runs the refresh from
[0017](0017-balance-snapshots.md). Nothing here is deployed. Tests build the two apps with
generated keys, the mock provider and a stand-in for Cloud Tasks.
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

**This is our recommendation for the ticket's open question, and the owner still has to
confirm it.** A bank outage usually ends within hours, but a week also covers a long one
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

Row security limits both to one owner at a time, as everywhere else. Two questions cannot
be asked for one owner, so each has a function that runs with the administrator's rights:

| Function | Used by | Returns |
| --- | --- | --- |
| `finance_sync.route` | Receiver | The owner and connection IDs for one provider ID |
| `finance_sync.owners_with_work` | Worker | The IDs of owners with something to send |

They return IDs only, and no other login can call them. The second one also returns owners
who [asked to be deleted](0022-export-and-deletion.md). The migration does not create
them, so the demo database never has them.

## Hosting settings

For the ticket that deploys this. All are needed to keep the worker private.

- Deploy the worker with `--no-allow-unauthenticated` and `--ingress internal`. Its
  endpoints check no credentials themselves. Cloud Run does it first.
- Give one service account `roles/run.invoker` on the worker only. Cloud Tasks and Cloud
  Scheduler [sign in as it](https://docs.cloud.google.com/run/docs/triggering/using-tasks),
  with the worker's address as the audience.
- The worker's own account needs `roles/cloudtasks.enqueuer` on the queue and
  `roles/iam.serviceAccountUser` on the invoker account. The receiver's account needs
  neither.
- Give neither service the administrator's database password. Set `POSTGRES_USER` and
  `POSTGRES_PASSWORD` to the service's own login, because the public `/readyz` uses them.
- Set the worker's timeout to 10 minutes (`RUN_LIMIT`), which must stay below
  `FINISH_WITHIN`. Limit the queue to a few attempts within an hour.
- Sweep every 5 minutes. That stays in the free allowance of
  [Cloud Scheduler](https://cloud.google.com/scheduler/pricing) and
  [Cloud Tasks](https://cloud.google.com/tasks/pricing) as checked on 2026-12-24.

## For later tickets

- **RKI-9** builds the two apps with `create_receiver` and `create_worker`. It supplies
  Plaid's transport, whose `PlaidProvider.webhook_key` is the key lookup, and the function
  that finds a connection's credential. Its connections must use the provider name
  `plaid`, and it must set the webhook address when linking.
- **RKI-9** should also check in Sandbox whether Plaid signs a repeated webhook again.
  Its documentation does not say. If it keeps the old time, repeats after five minutes are
  refused as too old, and the next planned refresh has to find the change.
- **RKI-14** can alert on `exhausted` jobs and on sweeps that answer 503. Jobs are never
  deleted, about two a day for each connection plus its events.
- `PENDING_DISCONNECT` and `NEW_ACCOUNTS_AVAILABLE` need the owner to act, so they are
  ignored until a screen can say so.

## Rollout and rollback

Apply 0009, then run `make db-worker` once with `WORKER_DB_PASSWORD` and
`WEBHOOK_DB_PASSWORD` set. The API and the demo do not use these tables, so the hosted
demo can stay at an older revision.

To roll back, pause the schedule and the queue, run `make db-rollback` at 0009, then
revert the change and run `make setup`. Only the record of past jobs is lost. After an
upgrade, run the job statements from `database.provision_worker` again.
