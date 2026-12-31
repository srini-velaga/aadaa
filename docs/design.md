# Designing for aadaa

Keep it calm, honest and plain. Put few words and few choices on a page: show what matters, and fold explanations behind it. Lead with one main figure per view, then give people the context to judge it. On [Overview](../apps/web/app/components/overview/reports.tsx), show “Net worth”, the amount, the change with its start date (“+$300.00 (+30.00%) since Nov 30, 2025”), then the date and how many accounts it counts (“Updated today · 5 accounts”). **Unknown is never zero.**

## Pages

| Address                 | What it answers                                                                                                     | In the demo                                                                                  |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `/overview`             | What do I own, does anything need a decision, and what happened this month?                                         | The same                                                                                     |
| `/trends`               | Where did the money go, and what is coming? Spending, Cash flow and Forecast                                        | Forecast has no [balances, paydays or plans](#optional-planning), and nothing can be watched |
| `/overview/recurring`   | What repeats, and what does it cost? Opened from Forecast, a plan and Transactions                                  | View only                                                                                    |
| `/transactions`         | What was that charge? Also the only place for [Needs review](#needs-review)                                         | View only                                                                                    |
| `/transactions/import`  | [Upload a file](#importing-a-file)                                                                                  | Not found                                                                                    |
| `/overview#accounts`    | Every account, bank and card reward, in [a sheet over Overview](#the-accounts-sheet). `/accounts` leads here        | Made-up accounts, with nothing to add or connect                                             |
| `/overview#add-account` | [How to add an account](#banks-and-accounts-kept-by-hand), in the same sheet                                        | The same made-up accounts                                                                    |
| `/investments`          | What is held in all accounts, and what has no price?                                                                | The same                                                                                     |
| `/settings`             | Appearance and the privacy policy, and with a sign-in also categories and rules, how to sign in, download or delete | Appearance and the privacy policy                                                            |

The [homepage](#homepage), [sign-in](#sign-in) and the [privacy policy](#privacy-policy) stand outside the menu. Each question has one page, and other pages link to it.

## Look

The owner approved this look on December 25, 2026 ([RKI-117](https://linear.app/rkive15/issue/RKI-117)).

### Tiles

Pages are made of large tiles with a 28px radius, 20px padding on phones and 28 to 32px on desktop, on a pale gray-green page. Tiles have no border or shadow. Set them side by side on desktop when they answer related questions, and one below the other on phones. Each page has one colored scene at the top, and at most one ink tile. The other tiles are white. Give each tile one main figure in bold (700 to 800), with the cents at half its size.

A page without figures has no scene. [Settings](<../apps/web/app/(shell)/settings/section.tsx>) is two white tiles, at most 736px wide, whose lines open in place, one at a time: Appearance and Categories & rules, then Sign-in methods and Privacy & data. Each line has a decorative icon on a mint square (`ICON_CLASS`), a heading and a few words. Appearance starts open. A link to a section, such as `/settings#categories`, opens it. A message about something the person asked for opens its section beside the open one, so that nothing is missed and nobody is interrupted. Nothing on the page is for operators. Panels inside a tile are filled with `page` and have no border.

Overview has net worth, what needs a decision, the accounts, the month so far and recent activity. The rest of spending, cash flow and what is coming are on [Trends](#trends).

Build tiles from [Tile](../apps/web/app/components/overview/tile.tsx). Its header names the dates that the tile covers and links to the page with everything. Give each tile a minimum height near its usual one, so that loading, failing and trying again move nothing else. Tiles that use the same request fail together, and the others stay. Put the content of an ink tile in `on-ink`, which turns the usual text, link and focus colors into their light versions.

A list that a tile cuts short ends in one entry for the rest, such as “4 more”, with the exact sum. Pressing it lists them.

| Token                   | Value                           | Use                                                                                                                                                          |
| ----------------------- | ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `page`                  | `#EEF2F0`                       | Page background                                                                                                                                              |
| `hairline`              | `#E0E8E4`                       | Lines between the parts of a tile                                                                                                                            |
| `mint`                  | `#A7E3C3`                       | Sky of the net worth scene, the homepage and sign-in, icons that open a tile, income bars on ink                                                             |
| `peach`                 | `#FFD9BF`                       | Sky of the spending tile                                                                                                                                     |
| `action`                | `#065B4C`                       | Main buttons and links                                                                                                                                       |
| `hill`, `on-hill`       | `#065B4C`, `#FFFFFF`            | Net worth hills and the first field, and text on them                                                                                                        |
| `dusk`                  | `#0B0B0B`                       | Spending hills                                                                                                                                               |
| `wheat`, `lake`, `clay` | `#F2B92E`, `#1B7F9E`, `#8C4A2F` | The second to fourth field                                                                                                                                   |
| `stone`                 | `#B3BCB7`                       | The field of everything after those                                                                                                                          |
| `cream`                 | `#F9F5EA`                       | The field of cash                                                                                                                                            |
| `mist`                  | `#6FB698`                       | Months without data in the net worth scene, the ground of a field scene without figures, far hill of the homepage, what an account holds in the next 30 days |
| `estimate`              | `#35836B`                       | Estimated months in the net worth scene                                                                                                                      |
| `ink`                   | `#0B0B0B`                       | Foreground, pressed choices                                                                                                                                  |
| `night`, `paper`        | `#0B0B0B`, `#FFFFFF`            | Surfaces that are dark in both appearances, such as the cash flow tile and the ground of a scene, and text on them                                           |
| `sun`                   | `#F26B21`                       | The sun only. It carries no data                                                                                                                             |
| `on-ink-spending`       | `#F08A4B`                       | Spending bars on ink, the bar of what is owed                                                                                                                |
| `on-ink-muted`          | `#B7C4BD`                       | Supporting text on ink                                                                                                                                       |
| `on-ink-housing`        | `#6C86F2`                       | Housing bars on ink                                                                                                                                          |
| `on-ink-transport`      | `#F27A3A`                       | Transport bars on ink                                                                                                                                        |
| `on-ink-groceries`      | `#2FBF8C`                       | Groceries bars on ink                                                                                                                                        |
| `on-ink-utilities`      | `#9A7BF5`                       | Utilities bars on ink                                                                                                                                        |
| `on-ink-dining`         | `#EC5C92`                       | Dining bars on ink                                                                                                                                           |
| `on-ink-health`         | `#50D2EC`                       | Health bars on ink                                                                                                                                           |
| `on-ink-shopping`       | `#F7C954`                       | Shopping bars on ink                                                                                                                                         |
| `on-ink-other`          | `#93A39B`                       | Other categories bars on ink                                                                                                                                 |
| `on-ink-panel`          | `#1A201D`                       | Detail panel on ink                                                                                                                                          |
| `on-ink-raised`         | `#2A322E`                       | Selected rows and transactions on ink                                                                                                                        |
| `on-ink-control`        | `#232A27`                       | Round controls and view switch on ink                                                                                                                        |

Use ink for text on mint, peach and mist, `night` on wheat, stone and cream, `paper` on lake and clay, white on action, and `muted` for supporting text on white and on the page. “On ink” below means inside `ink-tile` and `on-ink`.

### Appearance

aadaa follows the device's light or dark mode on every page, also the public ones, from the first visit. [Settings](<../apps/web/app/(shell)/settings/appearance-choice.tsx>) offers System, Light and Dark, each with the landscape in its own colors. The choice stays in the browser and holds one word, never anything about a person or their money. A browser that is too old for `light-dark()` stays light.

- The class names are the same in both. [globals.css](../apps/web/app/globals.css) gives every token that changes a light and a dark value, and [palette.ts](../apps/web/app/palette.ts) has the same two. So `white` is the color of a tile, `ink` the color of text, and in the dark they trade places. Don't use `dark:` classes.
- Use `night` and `paper` only for what is dark in both: the cash flow tile, the ground of a scene, the debt band and what lies behind a dialog. In the dark the cash flow tile has an edge (`night-edge`), so that it stands apart from the page.
- The night landscape has a deep green sky, mint hills with a light line, light birds and the same orange sun. Spending has a brown sky and clay hills. A month without data stays paler than the sky and has no line.
- Categories use their colors for ink in the dark, so each one keeps its hue.
- A script puts the choice on the page [before anything is drawn](../apps/web/app/appearance.ts), so nothing flashes. A change redraws nothing and keeps the selected month.
- [Tests](../apps/web/app/brand.test.ts) check the contrast of both sets, and [a browser test](../apps/web/app/components/shell/test_appearance_browser.py) checks the text on each page.

### Categories

A category has one icon and one color everywhere, whatever its rank. Both come from [category.tsx](../apps/web/app/components/category.tsx). Always write its name beside the icon or color. Categories outside this table are gray, with their own icon. One that a person added is gray too, and its icon is the first letter or emoji of its name, so nobody has to pick anything.

| Category    | Fill      | Icon and label text | Tint      |
| ----------- | --------- | ------------------- | --------- |
| Housing     | `#3B5BDB` | `#2B45AE`           | `#E3E8FB` |
| Transport   | `#E8590C` | `#A83F06`           | `#FDE5D6` |
| Groceries   | `#0E9F6E` | `#08694A`           | `#D8F3E7` |
| Utilities   | `#7048E8` | `#5433BD`           | `#E9E3FD` |
| Dining      | `#D6336C` | `#A32150`           | `#FBE0EA` |
| Health      | `#007891` | `#00566B`           | `#D6F4FA` |
| Shopping    | `#997000` | `#684900`           | `#FFF1BF` |
| Every other | `#6B7A73` | `#3C4843`           | `#E6EBE8` |

Check icon contrast on all seven tints in grayscale and with simulated color vision deficiencies. Some fills can look alike. Keep 2px gaps between the parts of a split bar and list each name with its amount. Leave a category that refunds made negative out of the bar, and keep it in the list. Don't print text on the fills: white is too faint on Transport and Groceries.

### Hills

Net worth and monthly spending are drawn as hills under a sky. The hills are the data, not decoration.

- Curve between months without rising above or dipping below the real figures.
- Start spending at zero, or lower when refunds make a month negative. Net worth may start higher, and then the page says where: “The hills start at $16K, not zero.”
- Draw a month without data as a pale gap marked “No data” (`mist` on mint, ink at 25% on peach), with no line across it.
- The net worth at the top is today's total and never changes on hover or focus. What it is made of, “Cash + investments − debt”, is behind “About this total” below the scene. A picked month is told in the line below the total. A button below the scene, pressed while it is on, names any other figure that the hills show.
- Draw estimated months of net worth lighter (`estimate`), with a dashed line. The dark hill and the solid line start at the first month with only reported balances. At rest the line is enough, so don’t write “estimated” on the hills or in the headline. Say it once when someone points at such a month, in its row of the table, and always to screen readers. Below the hills, “The dashed line is an estimate” is enough. How it is worked out, what a missing transaction does and which accounts are left out go behind “About this total”, or behind the line that names what is missing.
- Where the estimate can't cover every account, keep the net worth history and offer “Cash minus cards” as a button. Only then draw the estimate, under its own name ([rules](adr/0038-estimated-net-worth.md)).
- Cut every history where another account starts, also between reported days, because a line there would look like money earned or lost. Without a change to show, leave it out.
- Label the highest month with its amount.
- On hover, touch or arrow keys, show one vertical line and tell that month. Spending changes the figure above. Net worth leaves its total and writes the month, its amount and its change in place of the change over the period. Show **no circles**, on hover or at rest.
- Draw the spending hill in ink, without a line on top. It is on Trends, under This month.
- Take every change of net worth from the API. It compares only days that count the same accounts, and the page says why when there is no comparison.
- The [sun](../apps/web/app/components/hills/sun.tsx) stays in one place, in the sky beside the headline, where neither the hills nor a label cover it. The words leave it room. It never follows the pointer or the timeline.
- The scene settles once when the page opens, under the motion rules below. Keep the exact values in an expandable table.

Build both scenes from [the hills](../apps/web/app/components/hills/hills-scene.tsx).

### Overview

Net worth is the only headline. How much of the page it takes follows from what is known, never from how long someone has had an account. The rules are in [history-range.ts](../apps/web/app/components/overview/history-range.ts).

| What is known                  | What the scene shows                                                                                                                                                                 |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Nothing to count               | “Start with an account” and “Add account”. With only archived accounts “No active accounts”, and a way to restore one. Never say either while the accounts load or after they failed |
| One day, or fewer than 14 days | The amount, the date and the coverage. “Tracking balances since Dec 26” once there is more than one day                                                                              |
| 14 days up to two months       | The same with a low landscape, day by day                                                                                                                                            |
| Three months or more           | The full landscape and the choice of a [period](#period). A line that never moved stays low                                                                                          |

- Leave out the empty months before the first known balance, and keep every gap after it. Compare only days that count the same accounts, so an account that is added never looks like money earned.
- Name what a part of the money is: “Known balance” for one account and “Known net worth” for more. “1 of 2 accounts included” and “Rewards card unavailable” stay visible, and everything else about it is folded behind that line. Zero is a balance like any other.
- A date that all balances share is said once, under the amount. A row says “As of Dec 20” only when its balance is older. Don't call a balance “stale”. A bank that has to be signed in to again is a [decision](#alerts), with the button that solves it.
- The accounts come directly below, in the order cash, investments, other assets and debts, with their amounts in one line. Up to six are one list. More are in groups, with a subtotal only for groups of two or more. A debt says “Owed” or “Credit in your favor” beside its type. The rows add up to the total above them, and archived accounts are not among them.
- A row leads to what happened in it: the account's transactions, or its own view on Investments. With two or more of those, “All investments” below the rows opens them together. Something else, such as a car, opens the sheet. Going back returns to the same row.
- Beside the accounts on desktop, and below them on phones, are the month so far with a link to Cash flow, and the latest three transactions. Both use the rules of Trends and Transactions. The month says what was kept only where Trends does, and “Unavailable” otherwise. They name the accounts they come from when some are missing (“Everyday checking only”). Each tile loads, fails and tries again by itself.
- What is below the summary waits for its first answer, also when that is a failure, because its height is not known before. Then nothing moves.

Keep both line-drawn birds beside the sun in the mint sky even without a chart. Reserve space above the number on phones. Only text about twice as large takes their place there. A gap or a selected period never moves the artwork.

### The accounts sheet

Adding and managing accounts opens [a sheet](../apps/web/app/components/sheet.tsx) over Overview, from the right on desktop and from the bottom on phones. There is no page of its own for either.

- “Add account” beside the accounts opens the three ways to add one directly. “Manage banks & accounts” below them opens the banks with their accounts, those kept by hand, and the archived ones, folded, with “Restore”. When the account's bank is read again through a new connection, “Restore” first says that the money could count twice.
- The page behind it stays where it was and can't be reached meanwhile. The title gets the focus, Tab stays in the sheet, and Escape, Close, the browser's Back and a press beside it close it. The focus returns to what opened it. Typed text and a bank that is being connected stay until the page is left.
- Leaving a way to add an account closes the sheet when Overview opened that way, and otherwise goes back to managing. A failure to read the banks offers “Try again” in both places.
- After every change Overview reads its figures and accounts again, with the old ones in place until then.
- It is not a modal `<dialog>`, because Plaid's window goes into the page and could not be used under one.
- [Card rewards](#card-rewards) stand with their cards here. The demo has the same sheet as “Account details”, with nothing to change.

### Fields

What makes up a total is drawn as fields side by side under one crest: the positions on Investments, of one account or of all. A field's width is its share of the holdings that have a price, which can be less than the reported account value in the headline.

- The headline is the total. On hover, touch or arrow keys it changes to one field with its amount and share, and the other fields turn a little darker. The arrow keys start at the total, and Escape goes back to it.
- Write the name and the share in the field, and leave them out where they don't fit. The list below names every part with its amount, so no color stands alone. Each row of the list has the color of its field.
- Color the largest positions in the order of the table above. Everything after the fourth shares one gray field, such as “2 more”. Cash is always ivory and always last.
- Don't draw a part at or below zero. Say that it is missing, because the other shares are larger for it. Without a total above zero there are no fields.
- What is owed is a bar on ink below the fields, on the same scale. Where it is more than the total, the bar is cut off and the page says so.

Build them from [FieldScene](../apps/web/app/components/fields/field-scene.tsx).

### Investments

With several active accounts the page opens on “All investments”. A link can open one account at once, with `?account_id=` in the demo and through the memory of the tab when signed in. The picker beside the title switches between them, and so does one card per account with its reported balance. Going back in the browser returns to the view before. A single account has its name there instead of a picker.

- The headline is what was reported, as “Portfolio value” or “Brokerage value”, with who reported it and the day. Never add holdings to it. Say directly below it which account the total leaves out, how many holdings have no price and what the chart covers.
- The sun and both birds stay in the sky of every view. Leave out the fields and the ground when only one part has a price or there is no list of holdings, and say “100% in US stocks” instead.
- The band below the fields says “Allocation”, or “Shares of priced holdings” with their sum when that is less than the reported value. “Why do the amounts differ?” opens the reasons, and says that the gap is not an estimate. It is there too when the differences of two accounts cancel out.
- One list has every holding once, largest first, then cash, then what has no price. A row is its field's color, name, units, share and value. On phones the units are below the name and the share is below the value. It opens the price per unit, and with several accounts what each of them has, with its own day. Amounts of several accounts are sums of the cents that each one shows. One row is open at a time.
- Accounts stay in reach when the list of all of them could not be loaded.

Which holdings are added up is in [ADR 0061](adr/0061-all-investments.md).

### Forecast and recurring payments

Forecast says what is likely and what has a date, and keeps the two apart. Never call either one available cash or savings. Each part loads, fails and stays away by itself, and what is missing is never zero. From 700px it has two columns, and on phones this order:

1. [A warning](../apps/web/app/components/cash-ahead/cash-ahead.tsx) for every account that is expected to fall below zero: “**Checking may fall $150.00 below zero on Jan 2.** Its projected balance returns above zero on Jan 5.” It stays whatever account is chosen and however good the estimate is.
2. [The estimate](../apps/web/app/components/forecast/estimate.tsx) is the only mint tile: “Estimated January costs”, the amount in whole dollars, and “January 2027 · Based on past spending”. Show cents when whole dollars would not add up. Only two parts make a bar, `action` for “Scheduled bills” and `estimate` for “Other spending”. With one part say “No scheduled bills identified yet.” Add “Expected income” and “Estimated difference” once a payday is confirmed for that month, and leave out the difference while one has stopped. With too little history a white tile with the name of the month says when it can be ready.
3. [Projected balance](../apps/web/app/components/cash-ahead/cash-ahead.tsx) shows the next 30 days of one checking, savings or cash account and never a sum of several, so that savings can't hide what checking lacks. Say the starting balance and its day, then the lowest balance and its day. Draw one ink step a day over `mist` with a zero line, and peach below zero. The chart is a slider for the keyboard. Leave it out when nothing has a date. Say that everyday spending is excluded. “What counts” names pay that is late or not confirmed. Without a recent balance show the reason and no figure. A cash account in the accounts sheet links here. Leave that link out in the demo.
4. “Is this your payday?” is there while something is [suggested](#optional-planning).
5. [Upcoming](../apps/web/app/components/forecast/upcoming.tsx) has one row for each day of the chosen account, with a date box, each name, “Scheduled bill” or “Expected income”, and the signed amount. Put “about” before a varying one. A row opens to the balance before and after, and to what can be changed. Bills of other accounts wait behind a count. Rows stay when the balance is too old. When there is nothing, say so and offer “Plan a payment or transfer”. The demo lists the bills alone.
6. “Paydays”, and then the closed “Planning”.

Each part of the estimate opens what it is made of. The first lists every time a bill is due, by date. The second lists the months of history, newest first, marks the middle one or two, and opens a month to its categories and purchases. Call it past spending and never name what is coming. Show details only when they add up to the figure; otherwise keep the summary and say that details are unavailable. What was saved last month is in the recap of Cash flow.

The recurring list shows monthly and yearly costs side by side, stacked on phones. Put stopped payments last without amounts. Open one history at a time, oldest first, with the latest bar and label strong. Keep “Bring back” below the list.

### Alerts

Overview asks for decisions only. Directly below net worth, one white strip has a row for each bank that needs a new sign-in (“Reconnect Chase”, “Fix”) and then one row for everything in [Needs review](#needs-review) (“2 items need review”, “Review”). Without either there is no strip. Reading an alert never takes a row away; only solving it does.

“View all alerts” below it is a quiet, closed list of every alert, in the order of the API. Pressing one opens its bank, recurring payment, card categories or its month in Trends, and marks it as read. The cross only marks it as read and becomes a check. “Restore alerts” marks all of them unread. Leave the list out without alerts, and without an open account when all are about cards. Build both from [alerts.tsx](../apps/web/app/components/overview/alerts.tsx).

### Trends

Show Spending, Cash flow and Forecast as three visible choices. Links to the monthly review of before (`/trends#review`, also `#recap`) open the latest finished month in Cash flow. Net worth and its history are only on Overview. Whatever leads to them leads there.

- Spending has two views, “This month” and “History”. Both lead with a peach tile that has the amount, its date and the sun. Say what the amount doesn’t cover right below it: “Activity from Checking starts Dec 29.”, “No activity yet from Travel card.” Name only checking, cash and card accounts there. Below come “Where it went” and “Top merchants”, beside each other from 700px and below each other on phones.
- [This month](../apps/web/app/components/spending/pace.tsx) says “Spent through Dec 18”, the amount and “**$320.00 below** the usual $2,460.00”. The ink hill is what was spent and ends at the last known day. The dashed line is the [usual pace](adr/0051-spending-pace.md) for the whole month, in ink on the sky and in the color of the sky on the hill, so that it can be followed wherever they cross. Hover, tap or use the arrow keys to pick a day. A click, a tap and the keys keep it, because the link below opens the transactions until that day. Escape goes back. “Above” and “below” are facts, so neither has a color. “How we compare” has the months behind the usual pace and every day.
- Draw the hill when there is a usual pace, or when spending changed on at least three days. A few purchases are a list and no chart, so then the tile is only as tall as its words. Decide it from the data and never from the age of the account. Without a usual pace leave out the dashed line, and say under “How we compare” when it starts. Without a known day this month, or without an answer, open on History, and let “This month” say why.
- [History](../apps/web/app/components/spending/history.tsx) has the choice of period of Cash flow, then the amount of that period and “Monthly spending”: every period with its amount and a bar, the newest six first. A row chooses its period. A gap says “No transactions”, and neither a gap nor a refund has a bar. With only one period leave the list out.
- “Where it went” ranks all categories. When one account is known for longer than the others, say the larger amount below the title: “December so far · $2,140.80 with newer activity”. Give each row its name, its share, a right-aligned amount and a horizontal bar. Keep refunds negative and label them. With any negative category or a total at or below zero, omit all shares and scale positive bars to the largest purchase category. The panel of a category takes the place of the merchants, and on phones of both.
- [“Top merchants”](../apps/web/app/components/spending/merchants.tsx) has up to five ([rules](adr/0041-cash-flow-breakdown.md#top-merchants)) with their payments and category. A row opens in place to its dated payments, which add up to the amount. Leave the tile out when nobody can be named. It loads and fails on its own.
- “Period totals” at the end of History opens the totals of the latest 1M, 3M, YTD or 1Y, with their own choice of period and the income and spending of each month.
- Spending and Cash flow share one calendar choice. Start at the latest month with transactions. Show Month, Quarter and Year with earlier and later buttons and name the period beside them. Mark partial periods, keep gaps and show the selected period’s coverage. This month doesn’t change the choice. A category opens the same detail as Flow. Back returns to the row in that period.
- Spending and Flow share one category panel. Keep up to six periods ending at the opening row’s period. Draw a still line with the hills’ curve, a zero line, refunds below zero and shaded gaps with no connecting line. Underline the selected label and mark it with a vertical line. Hover, tap or use the arrow keys to change the period, amount, comparison and vendors together. Keep the selection when the pointer leaves.
- Show “Groceries · December” with “$264.00” and “+$24.00 · 10% above November”. Use the report’s comparison, including its matched dates for an unfinished period. Leave out percentages for partial periods and baselines at or below zero. Say when no comparison is available. Keep exact amounts under “View data”.
- “View 8 purchases” opens Transactions for the selected category and dates. Count only those purchases, use “transactions” when there are refunds and leave the count off when the vendor list is incomplete. Use the same private handover as Overview. Browser Back restores the category and selection. The panel’s Back returns focus to the original row.
- “Watch” on a category or merchant opens a small window with a name, an optional monthly target and what it includes. What is watched stands below the ranking as “Watching · December”, in the month on screen, and for a quarter or year in the latest month. Without anything watched, leave the section out. With a target show “$320 of $400”, a bar and “$80 left” or “$20 over”. Otherwise compare with the month before, or say that nothing earlier compares. A row opens its transactions, which add up to the same amount. “Manage” turns the rows into buttons for editing. Never add watches up ([rules](adr/0059-watches.md)).
- Cash flow has its period in [one row above the tile](../apps/web/app/components/cash-flow-view/period-bar.tsx): a list of periods between two arrows, then Month, Quarter and Year, then Flow and Compare. A period that still goes on is “December so far”. It opens on that one, with “View November recap” below the tile for the latest finished month. Leave the link out when no month is finished.
- The [ink tile](../apps/web/app/components/cash-flow-view/statement.tsx) says once what was kept: “You kept” with the amount, and “52% of income” only for a finished month that is known from start to end. A shortfall is “Spent above income” without a percentage. Below it come two ribbons in proportion, from income to spending and kept. A shortfall fills the gap on the left in gray, and refunds and money taken back have their own ends. Then “Where it went” and “Where it came from” list the same amounts, and a category opens its panel. Below 700px leave out the ribbons and show income and spending beside each other instead.
- When an account begins within the period, or a finished month isn’t known for all accounts, the figure is “Recorded spending” with “Partial coverage”, and one sentence names the account and its first day. Leave out what was kept, the percentage, the ribbons and Compare. Decide it from the data of that period and never from the age of the account. Someone who imports two years on the first day sees everything at once.
- Compare says “Compared with October · $468.00 higher net cash flow”, ranks the changes in spending by size and sets income and spending of both periods beside each other as bars. Changes below $10 are behind a count.
- Below a finished month, [a white tile](../apps/web/app/components/recap/recap.tsx) has two columns ([rules](adr/0052-monthly-review.md)). “What changed since October” has up to [three rows](adr/0053-what-changed.md), the largest first: “Groceries fell by $98” opens in place to “Maple Market accounted for $72.00”, and “See both months” opens Compare for that category. Say what the figures show and never why. “Balances & rewards” has the net worth change with its own dates and the card rewards as an estimate. Never repeat what was kept, and leave the tile out under Compare.
- The recap loads on its own. If it can’t, the recorded figures stay and the recap offers “Try again”. Until then a finished month doesn’t say what was kept, and nothing is compared, because only the recap knows about gaps. When someone comes back to the page after a minute or more, read the figures again and keep the old ones on screen until then, because an import can have finished.
- [Forecast](#forecast-and-recurring-payments) names its future month and year, and has no choice of period.

### The cash flow view

The round button on Cash flow and under “Period totals” opens every category as its own ribbon, full screen on ink. From Cash flow it opens the period on screen, and from the totals the latest month. Keep Flow and Compare, the period and Close above the figure. Escape and browser Back return to the tile.

- Draw Flow as one still SVG. Put income and refunds on the left, spending and money kept on the right. Cover a shortfall with “More than came in” on the left. Use mint fills for income and money kept. Keep the words white or muted, and “Kept” in mint.
- Give seven categories and five sources their own rows. Beyond that, the last row opens the smaller ones. In Compare, rank changes by size around a center line and fold changes below $10.
- Make each category label a button at least 44px high. Keep the ribbons still and list exact amounts for screen readers. Show whole dollars unless rounding would hide a nonzero amount.
- The panel shows the category, six periods and vendors. It replaces the chart below 700px. Back returns focus to the opening row. Leave a gap for a period without transactions.
- The panel and its transactions show spending, with purchases unsigned and refunds negative, while the transaction list keeps the account sign.
- In Flow and Compare, draw a dashed white line across the trend for the usual month when a spending alert matches the category and month, even after it was read. Include the amount in the scale, label it “Usual $243” in whole dollars and give screen readers the exact amount. Omit zero and leave the line out of quarters and years.

### Banks and accounts kept by hand

- Each bank is a tile with its status, its accounts and what can be done about it. A status is an icon and words, never a color alone. Where a panel asks for something, it opens in the tile, and the tiles beside it don’t grow with it.
- An account shows its balance and the date of that balance, because a bank can be up to date while one of its accounts is not. Its history opens below it.
- An account whose bank has no tile, such as when the banks could not be loaded, stays in the sheet under “Accounts from your banks”. Archived accounts have their own tile at the end, which starts closed. Each one can be restored there, unless a bank's account goes on with it.
- “Add account” is beside the accounts on Overview and beside the title of the sheet. It asks how: [Connect a bank, Upload a file or Enter by hand](<../apps/web/app/(shell)/accounts/add-account.tsx>), in that order. Then only the way that was picked is in the sheet, with “All ways to add” to go back. Never offer one way inside another.
- The [bank links](adr/0029-free-bank-links.md) that are used are counted below “Your banks”, and the limit is the first thing in “Connect a bank”. Once none is left, that way stays in place, is off, and says why.
- Leave out “Your banks” and “Accounts you keep by hand” while they are empty, instead of filling them with advice.

### Card rewards

In the accounts sheet, put one line below each open credit card’s balance. Start with **About $210 earned**, then the year, or the first day covered if that is after January, and the annual fee when known. These estimates never enter a total. Open one card at a time. Show every rate, highest first with “Everything else” last. Leave unknown amounts blank.

Search names and issuers on the page and credit OpenCard DB in the picker. Use pressed chips for added categories and inclusive dates. A new quarter alert has a card icon on mint and opens the form with the rate and dates filled in. Demo additions last only for the visit.

### Period

- Overview has one choice of period for net worth, 1M, 3M, YTD or 1Y. It offers only those that have something of their own to show, says “All” where the history is shorter than a year, and is left out until there are three months. It stands beside the page's title and above the scene on phones. “Period totals” on Trends has the same choice for spending and cash flow. Build it from [PeriodChoice](../apps/web/app/components/overview/period-choice.tsx).
- A period ends with the latest month that has transactions, not with today, and each tile shows its dates. Net worth ends with the latest balance. It starts with the month that the totals on Trends start with, unless its balances are older or more than a month newer. Then it counts back from its own month. One month of net worth is drawn day by day.
- A month that is not over says so beside the dates: “Dec 1, 2025 to Dec 9, 2025. December is not over.” Its row in the table is “so far”, and a sentence above the chart says that it does not compare with a full month.
- The old figures and their dates stay until the new ones arrive, and nothing moves. Screen readers hear both steps.
- A figure links to its transactions. In the demo the address has the filters. Where people sign in, the address is only `/transactions` and the filters go along [in the memory of the tab](<../apps/web/app/(shell)/transactions/handover.ts>), once and for the same session. A new tab shows every transaction.

### Repeating payments

A transaction in a recurring series has a repeat icon and its rhythm beside the category, such as “Monthly”, with “Repeats” for screen readers. Its details say when the next one is due and about how much, and link to the payment history.

[One form](../apps/web/app/components/bills/bill-form.tsx) says how often a bill comes, when it is next, whether the amount varies, and which payments belong to it. It opens in place, under “Make recurring” or “Change schedule” in a transaction’s details and in the recurring list, and everything in it is filled in from the payments. A payment stays where it was first shown when it is ticked. Those that only could belong are one press away. The line above “Save schedule” always says what will be expected, faded until the new answer arrives. Every save can be undone where it was made. A bill with a schedule offers “Stop” and “Remove schedule” in the list instead of “Not recurring”. On Trends, “Missing a bill?” leads to Transactions. The demo offers none of this.

### Optional planning

Forecast works without any setup. None of this has to be filled in. It needs a sign-in, so leave it out in the demo, and leave a tile out while the API does not have it. Savings goals and the Monthly plan are behind one closed row, “Planning · Optional”, and are read when someone opens it.

“Plan a payment or transfer” in Upcoming adds one that the owner knows of, and says that it moves no money.

[Paydays](../apps/web/app/components/paydays/expected-income.tsx) asks about regular pay. A suggestion has a tile of its own, “Is this your payday?”. It names the source, how often, about how much, the account and the next day, keeps the deposits it comes from one press away, and says “Excluded from projections until confirmed.” Its buttons are “Confirm”, “Edit” and “Dismiss”. When two rhythms fit equally well, the two are the buttons and each opens the form. A confirmed payday is one row in “Paydays” with its next day and amount. Opening it shows the deposits and what can be changed: the schedule, one skipped day, a pause, or removing it. Say in words when pay is late, paused or stopped, or when the account has no news. Every change can be undone where it was made. A confirmed payday counts in the projected balance, in the estimated difference and in the Monthly plan, and in no figure of past income.

[Savings goals](../apps/web/app/components/goals/goals.tsx) is never a page of its own. Each goal is one row with its name, how much of the target there is, by when, a thin bar and the amount for each month. Opening it says in one sentence how the missing amount and the months that count lead to that amount, and in another what this month still needs. Then come “Update progress”, “Edit”, “Pause” and “Remove”. A form says that nothing moves money. Every change can be undone in the line below. Removing a goal takes its progress along, so it asks first instead. Say in words when a goal is reached, paused or needs a new date.

[Monthly plan](../apps/web/app/components/monthly-plan/monthly-plan.tsx) comes last. While it is off, it is one sentence and “Set up a plan”. That opens a short review of the paydays, bills and goals, which the owner says are complete. Once on, lead with “Remaining in plan” or “Over plan by”, and never say that money is safe to spend. Below are four lines, planned income, spent so far, bills still due and savings reserved, and each opens what it adds up. When something is missing, say what in place of the figure and keep the lines. Name an account that is expected to fall below zero, also when the plan is positive, and name what does not count yet. Say when it was checked and that last month is not carried over. “Turn off” keeps everything that the plan counted.

### Needs review

- Transactions is the one place where questions are answered. Choose “Needs review” to open one tile above the results. Links to `/transactions#review` open it too. Show how many questions wait, or “Nothing needs review.” It holds every pair and every card without an answer, over the whole history.
- Overview shows their number as one row [under net worth](#alerts), and Trends shows “Needs review” with the number beside the totals that it can change. Both lead to that tile.
- Each pair asks one question with two buttons, “Same money, moved” and “Not a transfer”. The answer that stands is pressed and mint, and “Take back” appears beside it, also later in the transaction’s details. One sentence says what it means for income and spending. Confident matches are not asked about. Transfers with only one known side need no answer: Overview leaves them out, and elsewhere a single expandable count such as “3 one-sided transfers left out” holds them all. Build it from [TransferChoice](../apps/web/app/components/transactions/transfer-choice.tsx).
- An answered pair stays in its place until the page is left, in every period that it is in, so that nothing jumps and the answer can be changed. After that it is in the details of both transactions, where an automatic match can be rejected too. An answer that no longer fits, because one side changed, can only be taken back. On Transactions, a pair that was taken back leaves the tile when it is no longer asked about, for instance because another answer made it a confident match.
- The old questions stay until the new ones arrive. If they cannot be read after a saved answer, the section says so and “Try again” takes the focus that was in it. The demo lists the pairs without buttons.

### Importing a file

- [The import](../apps/web/app/components/csv-import/csv-import.tsx) is one white tile that goes through its steps, with “Earlier imports” below it on the first step and at the end. Each step says its number and takes the focus.
- What the page fills in from a file carries a mint “Suggested” mark beside its label until the owner changes it. A choice that could turn every amount around is not filled in: its reason stands below it with a button to agree.
- The review leads with money in and money out, so that a wrong sign shows. Rows that need a decision come next, in one panel for each kind with buttons for all of them at once. Rows that are ready come last.
- A long list shows 25 rows and then 100 more at a time. The button that adds the rows says how many, and waits until nothing is left to decide.

### Menu and rows

The menu names three places: Overview, Trends and Transactions. On desktop it is a white pill across the top with the current page in ink. Below 1,024px it is a bar at the bottom that stays in view and clears the home indicator. It has three icons without words, a house, a rising line and opposing arrows, each a third of the bar. The current one stands on a mint pill with an edge in `action` and heavier lines, and nothing moves when it changes. A name appears above its icon only under a pointer or with the keyboard, and Escape puts it away. Screen readers always hear it. The bar marks the page, so on its app pages below 640px the title is there for screen readers only, except on Transactions, where a button shares its line. A page that is not in the menu, such as [the import of a file](<../apps/web/app/(shell)/transactions/import/page.tsx>), keeps its title on phones too.

At the top right, a 44px [profile button](../apps/web/app/components/shell/profile-menu.tsx) opens a menu with Settings and Sign out. Pressing outside or Escape closes it. The demo offers Privacy instead of Sign out. Its “Demo” button, beside the profile, is the only place in the app that says what the demo is and links to how it was built. Settings holds passkeys and authenticator apps. Accounts and Investments are reached from Overview, at `/overview#accounts` and `/investments`.

When a transaction does not count, mute the merchant and use a regular-weight muted amount. Put a 14px line icon and a short label such as “Pending” under the merchant. Show a matched move once, unsigned, with two arrows and “Checking to Rewards card” in the Account column or phone account line. A single side keeps its sign and says “To” or “From”. Details repeat the label, explain why in one sentence and let you open the other side.

A choice that also changes past months first says how many transactions would change, in the place where it was made, and its button repeats the number, such as “Change 12 and use it from now on”. The choices that leave the past alone are beside it.

### A label of our own

A category that [we set ourselves](adr/0040-automatic-labels.md) has a small mint “Auto” beside its name, in the list and in the details. It goes away once the owner chooses. Nothing explains it on the page.

### A card that isn't linked

[The question](../apps/web/app/components/transactions/unlinked-card-choice.tsx) stands once per card, in “Needs review”, as a line with the card’s name and number of payments that opens one sentence and two buttons. It uses the caution color until it is answered. Then it leaves the tile, which says where to take the answer back: the details of each payment to the card, and Settings.

### A category for more than one

- [The category in the details](../apps/web/app/components/transactions/category-form.tsx) is one form: the category, “Use it for” (only this one, new ones, past and new ones), and the keyword. It starts at “Only this one”, and the rest appears when it is needed. Where a rule can't be used, one sentence says why.
- The keyword is filled in from the description. While it is edited, [what it matches](../apps/web/app/components/transactions/rule-matches.tsx) stays below it, faded until the new answer arrives, and the button waits too. Those that change come first, and the others say “stays as it is”.
- Say in one sentence what the category does to income and spending. A keyword that matches several people or merchants gets a notice with examples. It never stops the save.
- “New category…” is the last entry of the list. It asks for [a name and how it counts](../apps/web/app/components/transactions/category-fields.tsx), and nothing else. Adding it also gives it to the transaction.
- Settings lists the categories that a person added, and nothing about them before there is one. Its button names the number of transactions when how one counts changes, or when it is removed.
- The details and Settings name a rule by its keyword in quotes, such as “Dining, when the description contains “cafe””. A card that isn't linked is there as “Card in “…””, and can only be removed.

On desktop a long list is a table in a white tile. On phones each row is its icon and name, with the other columns as smaller text below and the amount on the right. Keep the real cells for screen readers, as [the transaction list](../apps/web/app/components/transactions/transaction-results.tsx) does.

### Transactions

The title shares its line with “More”, also on phones. “More” opens import, download and “Select multiple” in one panel, and is left out where none of them is offered, as in the demo.

Then come the search and “Filters”, which holds account, dates, category and status on every screen. It counts the active choices, a date range once, turns mint, and names them in a line below while it is closed. At 360 × 780 the first result must fit above the menu.

“Clear filters” stands beside “Filters” whenever the page shows less than everything, also when nothing matches. It empties the search, the filters, the ticks and the view at once and puts the focus in the search. Never offer a way to clear in the totals or in the list.

- Start on “All”. A check marks the current choice. “Needs review” opens the whole queue and keeps the filtered results below. “Recurring” shows only loaded rows identified by the payment history, up to the newest 12 per payment. Keep “Load more” and a link to all recurring payments. Offer downloads on the full filtered list because the download cannot select recurring payments.
- Keep pending separate and first. Group each table by day, newest first, with headings such as “Dec 23, 2026”, and “Dec 23, 2026 · Pending” for those. Give each row one icon tile and a plain category name. Use neutral opposing arrows for transfers. Align signed amounts on the right, keep refunds positive and let long merchants wrap. The whole row opens details and takes focus again on return.
- A bank's own text, in capitals or with underscores, is shown as a name: “Birch Cafe” for “BIRCH CAFE 0042”. A transfer without a readable name is called after the other account, such as “To Savings”. The details keep the “Original bank description”, and the search looks in it.

With a search or a filter on, one mint line stands directly above the rows, such as “$1,255.40 spent · $2,400.00 received” over “5 transactions · 1 pending · 1 moved”. It covers every match, not only the loaded rows. Refunds that are larger than the purchases read “$20.25 refunded”. Pressing it opens spent, income, net and why the others do not count. Leave it out without a filter, in “Needs review” and “Recurring”, and where the API does not send the totals. When nothing counts, say so instead of showing zero. After a change, keep the old rows and totals, faded, until both can be replaced together, and keep the reader's place.

“Select multiple” puts a checkbox in place of each icon, and the whole row ticks it, except the merchant, which still opens the details. A bar above the menu keeps the count and “Change category” within reach. Show what will change, what stays and why before saving, such as “2 will change · 1 already Dining”. Clear the ticks with every other filter or view. Outside this mode the category opens a list where one key press or tap saves. On phones the icon opens it.

“Download” opens its form in the panel of “More”, which says that the file has every match and not only the rows on screen.

## Words, numbers and states

- **Unavailable** means a figure is missing or cannot be shown reliably. Show zero only for a known zero.
- **Partial** means the figure covers only part of the whole. Give the count (“4 of 5 accounts included”) and explain exclusions.
- Say “You can link 3 banks in total, for free.” Never say “lifetime” or “for life”.
- **Stale** on Overview means an included balance predates the report day. Show the oldest included date separately from the time the data was read. A report can be both partial and stale.

On net worth and cash flow, use one expandable count such as “Partial: 4 of 5 accounts included”. Unsupported currencies count as exclusions. When bank transactions could not be saved, start with “Partial” and end with “some transactions missing”, even with every account included. Do the same for possible copies, with “possible copies left out”. With no known balance, show “Unavailable” for the amount and change and count zero included accounts. Keep “Stale” beside “As of” even with full coverage or a partial count. For full coverage use a neutral count without “Partial”. Open the count for the oldest included balance, read time, the other warnings and affected account names. Keep visible outside it: “Needs review”, accounts left out as possible copies with a link to the question, and how many transactions the owner left out, which is their choice and not a warning.

Follow Overview and Accounts for new displays.

- Write **Dec 4, 2026** with [formatTransactionDate](../apps/web/app/components/transactions/transactions.format.ts). It preserves the calendar day across time zones.
- Write **$1,234.50** with [formatExactAmount](../apps/web/app/components/charts/charts-format.ts), the source currency and `en-US`. For a single transaction, pass the decimal string through to preserve extra precision. Use `roundAmount` first for totals, balances and the value of a position, to the currency's digits, because one brokerage balance with four decimals would put them on net worth: [money](../apps/web/app/components/overview/format.ts) does both. Round the price of a position to 6 decimals, counted after the leading zeros of a price under 1. An amount that would read as zero keeps its digits. Use tabular digits to align figures. Transactions adds a plus sign for money in, such as **+$1,234.50**. [Accounts](../apps/web/app/components/accounts/accounts.tsx) spells out debt direction with “owed” or “credit in your favor”.

Plan four states for every data view. For **loading**, show the title and reserve space for the figures immediately. Leave amounts blank. Share the placeholder between the route and [Report](../apps/web/app/components/report.tsx). Only the page announces each loading section. For **failed**, name the failed section and offer “Try again”. For **empty**, explain what would appear there after a successful request with no records. For **partial**, keep known values visible and explain gaps beside them.

## Color and contrast

Use [globals.css `@theme`](../apps/web/app/globals.css) for utilities and [palette.ts](../apps/web/app/palette.ts) for runtime colors. Keep them in sync. [brand.test.ts](../apps/web/app/brand.test.ts) checks parity, literal colors, mint use and contrast pairs. Keep color values out of components.

| Token                 | Use                                                  | Avoid                                |
| --------------------- | ---------------------------------------------------- | ------------------------------------ |
| `ink`                 | Main text, focus outlines                            | Fading important figures             |
| `ivory`               | Labels on dark fills, the transaction details window | New backgrounds, text on light cards |
| `white`               | Cards, inputs, labels on dark fills                  | Text on mint or ivory                |
| `mint`                | Backgrounds, decorative hills, income bars on ink    | Text, borders, marks on white        |
| `action`              | Primary buttons, links                               | Income series                        |
| `muted`               | Supporting text, placeholders, input borders         | Text on mint                         |
| `soft`                | Quiet panels, loading and hover backgrounds          | Text or essential edges              |
| `warning` / `caution` | Warning text and edges / pale background             | Failure messages or pale text        |
| `error` / `danger`    | Error text and edges / pale background               | Ordinary spending or pale text       |

Require **4.5:1** for text, including placeholders and disabled labels. Use ink on mint. Require **3:1** for chart marks, control boundaries and focus outlines. The decorative sun in [Overview](../apps/web/app/components/hills/sun.tsx), the homepage and sign-in also uses orange. It carries no data.

## Layout, type and controls

- Center content with `.wrap` at 90% of available width, capped at 1,120px, or 1,200px inside the app. The [shell](../apps/web/app/components/shell/app-shell.tsx) places the menu across the top from 1,024px and at the bottom of the window below that. In a window under 20rem tall it scrolls with the page instead. App pages reach the edges of an iPhone, so anything attached to an edge, such as a side panel, adds the `safe-area-inset` of that edge. At 360px, check that long names wrap and amounts stay readable.
- Use self-hosted variable Figtree for body text, forms, headings and charts, including previews. Keep existing monospace text. Use semibold (600) headings and tabular digits for amounts, quantities, percentages and dates. Next.js downloads the Latin font at build time and supplies a size-adjusted fallback.
- Follow [Transactions styles](../apps/web/app/components/transactions/transactions.styles.ts). Notices use `rounded-2xl px-4 py-3` with a matching status border. Inputs use `rounded-xl`, white fill and a muted border. Use full pills for buttons and badges. Give buttons action labels to distinguish them from status badges.
- Give each target at least **44 × 44px** with `min-h-11` and enough width. Keep a visible 2px focus outline with 2px offset, inset where navigation could clip it.

## Charts and motion

Except for the hills, the fields and the cash flow view, pair [ChartPanel](../apps/web/app/components/charts/chart-panel.tsx) with [ChartCanvas](../apps/web/app/components/charts/chart-canvas.tsx). Give every chart arrow-key navigation and one “View data” table with exact values so nobody needs a pointer or color alone. How to read the chart goes behind “Help” beside it ([ChartHelp](../apps/web/app/components/charts/chart-panel.tsx)), not on the page. Name the chart in the label of both for screen readers. Keep the table available if drawing fails. Follow [the chart definitions](../apps/web/app/components/charts/charts-views.ts) for series colors, and shade unknown gaps. Cash flow is drawn only on ink. Its bars show income and spending, and the net is in the tooltip and the table.

Charts stay still, apart from the hills and the fields. Overview figures fade in over 200 ms with no movement and appear immediately under reduced motion. Loading pulses and spinners use `motion-safe` so reduced motion suppresses them. Controls can still transition between colors.

On each visit the sun and the hills or fields of a scene rise once and the birds glide in. The ink ground stays still, and nothing moves again when a month or a period is picked. The tile keeps its size from the route placeholder through loading, failures and retries. Use only CSS transforms and opacity with `cubic-bezier(.16, 1, .3, 1)`. Everything settles in 3.2 seconds (3.5 seconds maximum). Keep the resting pose in the SVG and enable motion only under `prefers-reduced-motion: no-preference`.

## Homepage

The [homepage](../apps/web/app/components/home/home.tsx), [sign-in](../apps/web/app/components/public-frame.tsx) and the [privacy policy](../apps/web/app/privacy/policy.tsx) are the only pages without the app menu. The homepage makes one invitation: a headline, one sentence and a single “Try the demo” that is whole on the first screen of a small phone. Don’t repeat it further down. Sign in stays quiet at the top, with “By invitation” beside it. Its landscape has the sky, sun and greens of the net worth scene, spans the window, ends in ink and follows the motion rules above. Its hills carry no data. Text on `ink` is white. A main button on `mint` is an ink fill with white text.

Below the landscape, three cards answer a question each and open the page that answers it: “What do I own?” Overview, “Where did it go?” Trends and “What was that charge?” Transactions. They stand beside each other from 1024px and below each other on phones. The footer says that aadaa is view-only.

The demo and the private site share the page. It asks the API for nothing, so it opens fast and works while the demo is down. The cards are [saved excerpts](../apps/web/app/components/home/excerpts.json) of real demo pages, with their dates, partial counts and unknown balances. Never show a figure that the demo does not show, or a page that is not in it yet. A [test](../tests/finance/postgres_homepage_browser.py) compares them with the demo. The picture of a shared link is [link-preview.png](../apps/web/public/link-preview.png), the wordmark over the same landscape.

## Sign-in

[Sign-in](../apps/web/app/components/auth/auth-panel.tsx) is one white tile in the homepage's sky, at most 408px wide, with “By invitation” at the top right. The page after a deletion is like it, at most 576px wide. The homepage's landscape stays at the bottom and keeps its size from step to step, and a tall tile stands in front of it. It carries no data and follows the same motion rules. From 640px it has no birds, because they would fly half behind a tile. The page hides what sticks out of its width, so long words must wrap, also at 320px with text twice as large.

Each screen has one task, one heading and one filled button, and nothing counts the steps. `make dev-web` shows them all with made-up answers at [`/preview/auth`](../apps/web/app/preview/auth/auth-preview.tsx).

- **Sign in** offers the passkey first and “Continue with email” right below it. Where passkeys are off or the browser has none, it is “Sign in with email” at once, and no passkey is mentioned.
- **First time here?** opens “Welcome to aadaa”, which says what comes next. Everyone takes the same steps after it, so nobody has to pick it. The privacy policy is linked here and wherever an email address is asked for.
- **Email code** and **Authenticator code** are always called that, so that they can't be mixed up. The address is masked. The page never says whether it has an account, and it always says what to do if no code comes.
- A refused code is said below its field, which keeps the focus. Once an emailed code is too old, “This code expired” offers a new one or another address, without a field.
- A passkey that was canceled is a plain notice, not a warning, with “Try passkey again” and email.
- When a request fails, the button that was pressed tries again. “Retry” is only there when no such button is left, as after a failed sign-out.
- A returning person goes straight to Overview. Only a first setup ends on “You’re ready”, with the way to Overview and to the sign-in methods in Settings, and with “Sign out”, because there is no menu. It tells a new person to wait until their account is open, because every other page would sign them out before that.
- The focus goes to the field of a form, and otherwise to the heading. What a button waits for is written on it and announced.

[Signing out](../apps/web/app/session/private-shell.tsx) starts at once and never asks first, because signing in again undoes it. The page gives way to “Signing out…” right away. Only when the session is confirmed to be over does sign-in take its place, with “You’re signed out.” above the heading. There is no page in between, and the line is gone after a reload or another visit. A sign-out that fails says so and offers “Retry”, and never claims that it worked. Other tabs say “You signed out in another tab”. Actions that can’t be undone still ask first and need a fresh code.

## Privacy policy

The [policy](../apps/web/app/privacy/policy.tsx) is one white tile in the same sky, at most 768px wide. Its tables are lists of a name and its details, side by side from 640px and stacked below. The demo and the private site show the same text. The homepage, sign-in and Settings link to it.

## Logo

Use the Ink kit artwork and [Wordmark](../apps/web/app/components/wordmark.tsx) with accessible name “aadaa”. Preserve proportions and leave at least half a lowercase “a” of clear space on every side. Use ink on light backgrounds and the kit's ivory on dark ones, which the component does by itself. Never retype the mark or use the concept board as artwork.

## Before opening a UI PR

- [ ] Capture 360px phone and desktop screenshots, light and dark, with made-up data only.
- [ ] If the demo's Overview, Trends or Transactions look different, take the [case study](case-study.md)'s screenshots again (1280×1000 at 2x, saved 1600 wide).
- [ ] Tab through controls, check focus and use chart arrows and tables.
- [ ] Check contrast on actual backgrounds, including disabled and error states.
- [ ] Enable reduced motion and verify that loading, the hills and the homepage landscape stay still.
