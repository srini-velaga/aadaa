# 0057 · Savings goals

For [RKI-232](https://linear.app/rkive15/issue/RKI-232). Someone who saves for something wants to know
what that takes each month, without keeping a budget. A goal is typed in by hand and is only a plan.
The code is `financial_core.goals`.

## The rule

- **A goal** has a name, a target in dollars and what there is so far. A date and an own amount for
  each month are optional.
- **The suggestion** is what is missing, divided by the months that count, rounded up to the cent.
  The last month takes only the rest, so nobody is asked for more than the target. $3,000 over six
  months is $500.
- **Which months count.** From the first month to the month of the date, both included. The website
  suggests this month, or the next one from the 16th on, and the owner can choose another. A month in
  which something was added does not count any more. So after a part of this month’s amount, the page
  says that the suggestion is for when nothing else is added this month.
- **An own amount** replaces the suggestion for this month and in the
  [monthly plan](https://linear.app/rkive15/issue/RKI-233). Without a date and without an own amount,
  nothing is set aside.
- **Progress** is typed in too: what was added or taken out, and on which day. Only what is there can
  be taken out.
- **This month’s amount** is worked out as the month began. What is added lowers what is left of it,
  and never the amount itself, so it can’t count twice. Whoever adds more than planned has set that
  much aside. What is taken out is spread over the months again.
- **A date that has passed** asks for a new one. The amount of that month stays until the month ends.
  An own amount goes on.
- **At or above the target** a goal is reached and needs nothing. That is how one is completed.
- **A paused goal** sets nothing more aside.
- **Several goals** add up. They are never matched to an account or to each other.

A goal never moves money. It changes no transaction, balance, income, spending, net worth or what was
saved. Removing one removes its progress and nothing else. Days and months are those of New York, as
in [0056](0056-cash-ahead.md).

## Limits

- Money that was really moved is not found. The owner types it in.
- When the same goal is changed in two windows at once, the last save counts. Progress from both
  stays, because each entry is saved on its own.
- Whoever sets less aside than suggested sees a higher suggestion next month, and no warning.

## What is stored

| Table           | Content                                                                                                                                        |
| --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `savings_goals` | The owner, a random ID, the name, the target, what there was at the start, the first month, the date, the own amount, and whether it is paused |
| `goal_progress` | The goal, a random ID, the amount and the day                                                                                                  |

Everything else is worked out each time. Both tables are limited to their owner by row security and
foreign keys, are in the [export](0022-export-and-deletion.md) as `savings_goals` and
`savings_goal_progress`, and are erased with the owner. The [log](0031-activity-log.md) has only the
random ID of the goal.

## API

| Request                                       | Answer                                                                                                |
| --------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `GET /v1/savings-goals`                       | Every goal with its state, the suggestion, this month and its progress                                |
| `PUT /v1/savings-goals/{id}`                  | Saves one under an ID that the website makes. Its progress stays. One that is not new has to be there |
| `DELETE /v1/savings-goals/{id}`               | Removes it and its progress                                                                           |
| `PUT /v1/savings-goals/{id}/progress/{id}`    | Records what was added or taken out                                                                   |
| `DELETE /v1/savings-goals/{id}/progress/{id}` | Removes one entry                                                                                     |

Repeating any of them is safe, and each returns all goals. A person can have 20 goals, and 500
entries in each. The demo has none of this.

## Rollout

0. The privacy policy names savings goals. Everyone with an account gets an email before this starts
   for them.
1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0034, after 0033. It adds two empty tables. Then run this for a website login created before
   it, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT, UPDATE, DELETE
    ON public.savings_goals, public.goal_progress TO finance_private;
```

And for the worker's login, if there is one. Run it apart from the first, because one missing
login undoes everything that is sent together:

```sql
GRANT SELECT (owner_id), DELETE
    ON public.savings_goals, public.goal_progress TO finance_worker;
CREATE POLICY worker_erases ON public.savings_goals AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = savings_goals.owner_id
    ));
CREATE POLICY worker_erases ON public.goal_progress AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = goal_progress.owner_id
    ));
```

3. Deploy the worker, then the API, then the website. The new worker and the new API do not work
   without 0034, except for the demo. The website leaves the goals out while the API doesn’t have
   them.

## Rollback

Deploy the older website, API and worker. The tables can stay, and the older worker can still delete
accounts. `make db-rollback` at 0034 stops without changes while any goal is stored, because it
exists nowhere else.
