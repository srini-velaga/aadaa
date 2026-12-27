# 0033 · What each person costs a month

Proposed for [RKI-143](https://linear.app/rkive15/issue/RKI-143). Plaid charges for each
linked bank and month and has no spending cap, so the cost for each person has to be known
before the first invitation.

## Decision

One command counts it from what is stored anyway:

```sh
make costs ENV_FILE=.env.private
make costs ARGS="2026-12 --google-bill 1.20 --plaid-bill 2.10" ENV_FILE=.env.private
```

It prints one month in UTC, the current one if none is given: every person by random ID, the
total, what is paid anyway, and who has a bank linked but has not used aadaa for 30 days. No
bill is read from anywhere, because that would need new access to paid accounts. You type in
what Google and Plaid ask for.

Almost everything exists already. New is only the time at which we noticed that a bank's access
had ended without us, in `provider_connections`. All of it is deleted with the account.

## What counts

**Plaid.** Each linked bank counts once in each month from the one in which it was linked to
the one in which its access ended, also while it is broken or paused. A bank that shares
investments counts once more for each month from the one in which the person agreed. This is
how Plaid [bills](https://plaid.com/docs/account/billing/) these products: whole months, never
split.

| Case | Counted until |
| --- | --- |
| Disconnected, and Plaid confirmed it | That month |
| The bank or the person ended the access there | The month in which we noticed, which `access_ended_at` keeps |
| Disconnected, but Plaid never confirmed it | Now, because it may still cost money. The output says how many there are. It ends with the [last step](../alerts.md#plaid-has-confirmed-the-end) after Plaid's support has helped |
| Linked at the bank, but refused here and ended at once, such as a duplicate | Its one month. `bank_link_not_kept` in the [activity log](0031-activity-log.md) records it for a year |

Two things may differ from the bill. A bank that turns out to have no investments counts as
sharing them, because Plaid doesn't say whether it charges for that. And a new link whose
details Plaid could not deliver is ended at once and counted like a refused one, though Plaid
may not charge for it. If ending either of them fails, only a line in the API's log shows that
it may still cost money: `was linked but not removed` or `was linked but may not be stored`.

**Google.** The bill of the month is divided by the number of bank updates of each person,
because those are what keeps the worker busy. This is a simple rule, not a measurement.

**Supabase, Vercel and Gmail** cost nothing on their free plans. The command measures the
size of the database. It names the other limits and where to see them, or compares them with
what you type in, such as `--used supabase-traffic=1.2`. The names are `supabase-traffic`,
`vercel-requests`, `vercel-traffic` and `gmail-emails`.

## Prices

Plaid publishes no prices, and its terms call them confidential, so the real ones never go
into this repository. Put them into `.env.private`, in USD a month for one bank:

```text
PLAID_TRANSACTIONS_PRICE=
PLAID_INVESTMENTS_PRICE=
```

Without them the command uses $0.30 for each and says that these are estimates. For
transactions that is what other customers reported. For investments we found no number at
all. If a plan is no longer free, add `SUPABASE_PRICE`, `VERCEL_PRICE` or `RESEND_PRICE`, for a
whole month. The last one is for the service that [sends the emails](../private-environment.md#sign-in-emails).

## A month that is over

```sh
make costs ARGS="2026-12 --google-bill 1.20 --plaid-bill 2.10 --save" ENV_FILE=.env.private
```

`--save` keeps its totals and prices in `cost_months`. After that, neither a new price nor a
deleted account changes them, and it can't be saved twice. So it needs both bills, also if one
is 0, and both real prices. The people of that month are still counted from their own records,
with the saved prices. What is missing up to the total is shown as "Accounts deleted since".

**Deleting an account** deletes the records that its costs are counted from. Before that, in
the same transaction, the worker adds its numbers of each month to `deleted_account_costs`,
which has one row for each month and no ID. From then on the account is only counted there,
also while a bank waits for its end. If Plaid only confirms the end of the access in
the next month, that one is missing there. The comparison with Plaid's bill shows it.

The [checks with test banks](../bank-updates.md) leave such numbers too, although Plaid's
Sandbox is free. Before the first real bank, run `DELETE FROM deleted_account_costs;` in
Supabase's SQL editor.

## Access

The login `finance_usage` of [0032](0032-usage.md#access) runs the command. Three views in the
schema `finance_costs` give it, for each random ID, when a bank was linked and ended, whether
it shares investments, and the number of updates in each month. It learns no bank, account or
amount. The only thing that it can write is a new row in `cost_months`.

For a worker login created before 0021, and again after a downgrade and upgrade:

```sql
CREATE FUNCTION finance_sync.keep_costs(owner uuid) RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = ''
    AS $$
        INSERT INTO public.deleted_account_costs AS kept
            (month, banks, investments, updates)
        SELECT month, sum(banks), sum(investments), sum(updates)
        FROM (
            SELECT month, 1 AS banks, investments::int, 0 AS updates
            FROM finance_costs.bank_months WHERE owner_id = owner
            UNION ALL
            SELECT month, 0, 0, updates
            FROM finance_costs.update_months WHERE owner_id = owner
        ) used
        WHERE EXISTS (SELECT FROM public.erasures e WHERE e.owner_id = owner)
        GROUP BY month
        ON CONFLICT (month) DO UPDATE SET
            banks = kept.banks + excluded.banks,
            investments = kept.investments + excluded.investments,
            updates = kept.updates + excluded.updates
    $$;
REVOKE ALL ON FUNCTION finance_sync.keep_costs(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION finance_sync.keep_costs(uuid) TO finance_worker;
```

And for `finance_usage`, if it exists:

```sql
GRANT USAGE ON SCHEMA finance_costs TO finance_usage;
GRANT SELECT ON finance_costs.banks, finance_costs.bank_months,
    finance_costs.update_months TO finance_usage;
GRANT SELECT ON public.deleted_account_costs TO finance_usage;
GRANT SELECT, INSERT ON public.cost_months TO finance_usage;
CREATE POLICY usage_reads ON public.deleted_account_costs
    FOR SELECT TO finance_usage USING (true);
CREATE POLICY usage_reads ON public.cost_months
    FOR SELECT TO finance_usage USING (true);
CREATE POLICY usage_adds ON public.cost_months
    FOR INSERT TO finance_usage WITH CHECK (true);
```

## Rollout and rollback

The privacy policy must describe these records first.

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0021 and run the statements above.
3. Deploy the worker, then the API.

The new worker needs the function, or no account can be deleted. The older code works with the
new tables and views, but an older worker deletes accounts without keeping their numbers.

To go back, deploy the older worker and API. `make db-rollback` at 0021 deletes the saved
months. Never run it while the new worker is deployed.
