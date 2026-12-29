# 0048 · A schedule that the owner sets for a bill

For [RKI-222](https://linear.app/rkive15/issue/RKI-222). The rule of
[0044](0044-recurring-payments.md) misses some bills, for the reasons listed there. It stays as it
is. Instead, the owner can say which payments are one bill and how often it comes. The code is
`financial_core.schedules`.

## The rule

- **The owner's schedule comes first.** The payments they picked, and others that fit, belong to it.
  The automatic rule only looks at what is left, so a bill is listed once and expected once, also
  when that rule would have found it by now. Without the schedule it looks at them again.
- **What fits** has all of these:
  - Its description has the words that all picked ones share, without numbers, names of months and
    words that name nobody, such as “payment” or “check”. If they share none, it has all the words of one of
    them.
  - It costs at most twice or half as much as the one before.
  - It is within 3 days of an expected day for a weekly bill, 5 for one every two weeks, 10 for a
    monthly one and 20 for the others.
- **One payment for each expected day.** If two fit, the closest amount counts, then the closest day.
  An amount stays out if the payee also charged one that is closer to it beside this bill, because it
  belongs to another subscription. The owner can take a payment out too.
- **A payment that fits two bills** belongs to the one that was saved first. Each save goes behind
  the others, so a new bill takes none of theirs.
- **A typed amount** counts beside the one before, for the first payment after the save. So the first
  full price after a trial is recognized. If only that let it in, or the owner picked it, the payment
  after it can also be like the one before it, because a single bill can be much higher or lower.
  Until two payments in a row are alike, the next one can be like either of the last two.
- **The next amount** is the last price, or what the owner typed until the next payment joins, on
  whichever day that was posted. For a bill that varies it is the middle one of the last six, from the first payment on.
- **The end of a month.** The 31st is the last day of a shorter month, and the 31st again after it.
  If the next day is the last one of a short month, the day that most picked payments came on tells
  which day is meant. A later change keeps it, unless the owner chooses another day.
- **Another rhythm** counts from the last payment and keeps the day of the month that the owner set.
- **From when.** It counts from the save on. What was posted, income and spending never change.
- **A bill that does not come** is expected again the next time. After two in a row it has stopped,
  until one comes. That needs news from the account, so a bank that is silent ends nothing. A closed
  account has missed only the days until today, because the bill can go on with another one.
- **Stopped by the owner.** Its history stays, and what comes after that day is not part of it.

A picked payment that does not count as spending, such as a pending one or one that was left out, is
no payment of the bill until it does. The same goes for one that was paid back in full within 30
days. A schedule without any payment that counts is not listed, and gives its payments away when
the owner picks one of them for another bill.

The next month ([0045](0045-looking-ahead.md)) takes every payment of a schedule out of the usual
month and counts the expected ones instead, as for a recurring payment that was found. An account
without news makes no difference here.

A change saves every payment that is ticked as picked, so that saving again can't lose one.

## Limits

- A payment more than ten days from a monthly day belongs to it only if the owner picks it.
- When a description changes completely, the owner has to pick the new one once. The same goes for
  each check, because its description names nobody.
- Something else that the payee charged once can be closer in amount to a later bill that varies.
  Then that bill stays out until the owner picks it.
- When a bank takes over the days of an uploaded file, the picked payments of the file leave the
  ledger. The schedule is not listed any more, and the automatic rule looks at the payments again.
- “Undo” brings a schedule back without the payments that another schedule took since. If that
  happened in another window, it is refused and says so, and nothing changes.
- One payment that is late can be taken for the next one, or the other way round, if they are ten
  days off.
- Two parts of one bill in the same month both belong to it if they were picked, but the next
  amount is that of one part.

## What is stored

| Table | Content |
| --- | --- |
| `bill_schedules` | The owner, a random ID, the rhythm, the next day when it was saved, whether it varies, an amount if they typed one, when it was stopped, its turn among the owner's schedules, and the day of the month that is meant behind the last day of a shorter one |
| `bill_payments` | The owner, the schedule, a transaction, and whether it is one of the bill or not |

What fits is worked out each time and not stored. A transaction is one of a single bill. The answers
follow a transaction that its source replaces and go when its import is undone, as in
[0009](0009-ledger-storage.md). A schedule without any goes too. Both tables are limited to their
owner by row security and foreign keys, are in the [export](0022-export-and-deletion.md) as
`bills_you_set_up` and `bill_payments_you_chose`, and are erased with the owner. The
[log](0031-activity-log.md) has the random ID.

## API

| Request | Answer |
| --- | --- |
| `POST /v1/bill-schedules/preview` | What a schedule would be with these payments, and others that could belong to it. It suggests what is left out. Nothing is stored |
| `PUT /v1/bill-schedules/{id}` | Saves it under an ID that the website makes, and returns the recurring payments. Repeating it is safe |
| `DELETE /v1/bill-schedules/{id}` | Removes it, and returns the recurring payments |
| `GET /v1/recurring-payments` | Has the schedule in the payment that it is for |

A payment that already belongs to another listed schedule is refused, so two tabs can't make one bill twice.
A person can have 100. The demo has none.

## Rollout

0. The privacy policy names the bills that someone sets up. Everyone with an account gets an email
   before this starts for them.
1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0031, after 0030. It adds two empty tables. Then run this for a website login created
   before it, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT, DELETE ON public.bill_schedules, public.bill_payments
    TO finance_private;
```

   And for the worker's login, if there is one. Run it apart from the first, because one missing
   login undoes everything that is sent together:

```sql
GRANT SELECT, INSERT, DELETE ON public.bill_payments TO finance_worker;
GRANT SELECT (owner_id), DELETE ON public.bill_schedules TO finance_worker;
CREATE POLICY worker_erases ON public.bill_schedules AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = bill_schedules.owner_id
    ));
```

3. Deploy the worker, then the API. The new worker and the new API do not work without 0031, except
   for the demo.

## Rollback

Deploy the older website, API and worker. The tables can stay, and the older worker can still delete
accounts. It leaves an answer with a transaction that is replaced, so a picked payment can go from a
bill. `make db-rollback` at 0031 stops without changes while any schedule is stored, because it
exists nowhere else.
