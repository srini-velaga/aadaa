# aadaa case study

Srinivas Velaga, December 24, 2026

aadaa is a view-only personal finance web app for US accounts, so it can't move money. It shows net worth, spending and investments, and it says so when a number is incomplete. The demo is live with made-up data and needs no sign-in: [aadaa-seven.vercel.app](https://aadaa-seven.vercel.app). The code is in [this repository](https://github.com/srini-velaga/aadaa).

## The problem

Adding up bank data naively gives wrong answers. A card payment looks like spending even though the purchases were already counted. A missing balance looks like zero. A pending charge comes back later under a new ID and gets counted twice.

In the demo's sample year, adding up every outflow gives $54,391.52. The app counts $30,195.33 as spending. The difference is transfers between the owner's own accounts, card payments and refunds. The app's job is to get the second number, and to show why a row wasn't counted.

<!-- The next paragraph is in the owner's own words. Don't reword it. -->
I always needed a place where I can dive deep into my personal finances: my spending patterns, current savings, debt and custom alerts. I checked multiple sites that offer similar services, but none fully met my expectations, and most were restricted in one way or another. This was a good time to start the application I had long wanted.

## A two-minute walkthrough

1. **Open the [overview](https://aadaa-seven.vercel.app/overview).** Net worth is $26,929.52, and the page says that 5 of 5 accounts are included. The sample year is complete. With a real bank that stops answering, the same line says "Partial", and the missing account is left out instead of counted as zero.
2. **Look at the net worth hills.** Hover, tap or use the arrow keys to read each month. A month without a balance would be a pale gap marked "No data", with no line across it.
3. **Open [Accounts](https://aadaa-seven.vercel.app/accounts).** The four accounts and the card add up to the figure on the overview, and the $642.18 owed on the card is taken off. Use the browser's back button to return to the overview.
4. **Open [Trends](https://aadaa-seven.vercel.app/trends) and select Dining.** It shows the last six months, and "View 4 purchases" opens the transaction list with the same dates and category, so a category total can be traced to its rows.
5. **Go back and select "Forecast".** The sample year makes January likely to cost $2,319, of which $1,701 is recurring. Select "All recurring", then "City Power", to see the bills that its estimate comes from.
6. **Open [Transactions](https://aadaa-seven.vercel.app/transactions) and find a card payment.** Its amount is gray, and a small sign names the other account. Select it for the reason: the purchases on the card are already counted.
7. **Open [Investments](https://aadaa-seven.vercel.app/investments).** Three funds and cash explain all of the $17,786.20 that the brokerage reports. A holding without a price would be listed as unavailable, and the page would say how much of the account has one.

![Overview page: net worth $26,929.52 on January 1, 2026, drawn as hills over the twelve months before](case-study/overview.png)

*Net worth over the sample year. The hills start above zero, and the page says where.*

![Trends page: $3,283.13 spent by December 31, 2025. That is $959.73 above the usual $2,323.40, drawn as a black hill that ends above a dashed line for the usual month](case-study/trends.png)

*December against a usual month. The categories follow below, and each leads to the purchases behind it.*

![Transactions page: moves between own accounts and card payments have gray amounts, each with a small sign that says why](case-study/transactions.png)

*Card payments and moves between accounts don't count as spending. Their amounts are gray, and a small sign says why.*

## Architecture

One repository holds three separately built parts: the web app, the API and a background worker. The main money calculations live in a plain Python package that the services share, so they can be tested without a server or a database.

![Diagram of the demo. A visitor's browser gets pages from the Next.js web app on Vercel. The web app calls the FastAPI service on Cloud Run, which holds the main money calculations in a plain Python package. The API reads PostgreSQL on Supabase through a read-only login. Not in the hosted demo, but built and tested: private endpoints, bank connection through Plaid, which is used on a private copy, and a background worker. Not proven yet: months of real bank updates and more than a few users.](case-study/architecture.svg)

*What runs in the demo, and what doesn't.*

The demo API gets one database login, which can read and not write. It receives no sign-in settings and no login for private data. ([Hosting decision](adr/0012-hosting.md), [deploy script](../infrastructure/deploy-api.sh))

## Three decisions that shaped it

**Unknown is never zero.** A missing balance, price or month stays unknown from the database to the screen, and every total says which accounts it covers. The cost is more work on every page: each one needs a partial state, and a chart can have gaps. ([Money and ownership](adr/0002-money-and-ownership.md), [overview rules](adr/0011-overview-and-coverage.md))

**The database enforces who owns what.** PostgreSQL row-level security filters everything the API reads and writes by owner, and foreign keys include the owner. The API refuses to run a query under a login that could bypass this. If application code forgets a filter, the database still returns nothing from another owner. The cost is that every query must run in a transaction that sets the owner first. ([Decision record](adr/0002-money-and-ownership.md))

**Transfers are matched only when there is one possible answer.** Two rows pair automatically only if the amounts are exact opposites, the dates are close, the categories fit and no other row could match. Unclear pairs go to the owner for review. The cost is that a payment to a card the app doesn't track is left out of spending, so the app asks about that card once and counts its payments if the owner says so. ([Decision record](adr/0007-cash-flow-and-transfers.md))

## Failure recovery: the charge that changes its ID

When a pending charge posts, the bank data provider can send it as a new row with a new ID. Updates can also arrive twice, out of order, or be withdrawn. If you had already recategorized the pending charge, or told the app that it isn't a transfer, that answer has to follow the charge to its new ID.

The first version handled the simple case. Code review then found ways to break it before it merged:

- Two syncs, each replacing one side of the same transfer, could run at once and lose the owner's answer.
- Replaying the oldest row in a chain of replacements counted the charge twice.
- When the provider corrected which row had been replaced, the wrongly hidden row stayed hidden.

The fix was to stop reacting to each event. After every write, the app looks at all known versions of that charge and works out which one is current, using only what the provider last said about each. The owner's answers then move to that version. A lock per owner makes ledger writes take turns, because a transfer spans two accounts. ([Decision record](adr/0009-ledger-storage.md), [code](../database/ledger.py), [pull request with the findings](https://github.com/srini-velaga/aadaa/pull/2))

The tests replay each of these cases against a real PostgreSQL database. To see that the lock matters, make `lock_ledger` return immediately and run `.venv/bin/python -m pytest tests/finance/postgres_ledger.py -k concurrent`. It fails, because the owner's answer is left attached to a row that has been replaced.

These tests use synthetic data only.

## Measured results

The spending, the tests and the length of the full check are from December 30, 2026. The outage and the two live timings were measured on December 24. The commands assume a clone set up with the [README](../README.md). The browser tests also need `.venv/bin/playwright install chromium --only-shell`.

| What | Result | How to repeat it |
| --- | --- | --- |
| Spending in the sample year | $30,195.33, against $54,391.52 if every outflow is added up | Add the negative amounts from [`/v1/demo/transactions`](https://aadaa-api-tjjgekboia-ul.a.run.app/v1/demo/transactions), following `next_cursor`, and compare with the overview |
| Automated tests | 4,561 passed on commit `9ab369e`: 2,443 Python, 694 against PostgreSQL, 1,095 web and 329 in a real browser | `make test`, `make check-database`, `make check-demo`, `make test-previews` |
| Database outage | API and worker stay up, report "not ready", and recover without a restart | `make build-api build-worker smoke-services` |
| Full check of the main branch | Median 14.6 minutes over the last 20 successful runs. It takes longer as tests are added: 18.9 minutes for commit `9ab369e`, up from a median of 7.0 over the first 43 runs | [CI runs on GitHub](https://github.com/srini-velaga/aadaa/actions/workflows/ci.yml?query=branch%3Amain) |
| Live overview page, HTML only | Median 438 ms over 20 requests, down from 745 ms that morning | `curl -s -o /dev/null -w '%{time_total}\n' https://aadaa-seven.vercel.app/overview` |
| Live overview API | Median 271 ms over 20 requests, down from 664 ms. A health check with no database takes 103 ms | The same command with `/v1/demo/overview` and `/health` on the API address |

**What made it faster.** That morning, even an endpoint with one small query took about half a second, against a tenth of a second with no database. The API was opening a new database connection for every request. It now shares a small pool of connections, and each transaction still sets its own owner. ([Pull request](https://github.com/srini-velaga/aadaa/pull/25), with its own separate timings) The page itself also changed that day, so the pool may not explain all of the page's gain.

The live timings came from cloud machines in the US and include opening the connection to the site.

## How it was built

AI agents wrote much of this code, and the history shows it. Of the first 72 commits on main, 57 name Claude as co-author. OpenAI's Codex wrote the first versions of the demo's overview, accounts, transactions and investments pages.

The work was split into small tickets, usually with one pull request each. Before merging, the automated checks had to pass, and an AI reviewer had to have no blocking finding open. Codex did most of the reviews. When its usage limit was used up or close, separate Claude agents reviewed instead.

Codex left 17 findings on 10 of the first 48 pull requests in this repository, and all 17 were fixed.

One of those findings would have mattered in production: the command that rolls back the local database could have run against the hosted one. It now always targets the local machine. ([Pull request](https://github.com/srini-velaga/aadaa/pull/13))

<!-- The next paragraph is in the owner's own words. Don't reword it. -->
I let the AI agents do the work. I decided which stack to use, and I suggested changes based on the user experience instead of diving through the code.

## What it does not do yet

- **Real banks are new.** All data in the demo is made up. Real banks can be connected only on a private copy, by invitation. That works, but it has run for days, not months.
- **No sign-in on the demo.** Sign-in with a passkey, or with an email code and an authenticator app, is built and tested, and switched off here. It has only run on a private copy.
- **Alerts are only in the app.** They tell me about unusual spending, a recurring payment that went up, a paycheck, a new quarter for a card's rewards, or a bank that needs a new sign-in. Nothing goes out by email or to a phone. I can set my own monthly target for a category or merchant, but going over it shows only in Trends.
- **The demo is view only.** Categories can't be edited. My own targets, the next 30 days of cash, expected income, savings goals and the monthly plan need a sign-in, so the demo leaves them out.
- **Deployment is partly manual.** The demo's website updates on merges to main. GitHub tries each new API on a temporary database, and I approve it before visitors get it. The private copy is still updated by hand. There, I rehearsed going back one version of the website and the API. Nightly backups are set up too, and I restored the first one on my own computer.
- **It runs on free hosting.** The database can pause after a quiet week and has to be resumed by hand.
