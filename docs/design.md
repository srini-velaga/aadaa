# Designing for aadaa

Keep it calm, honest and plain. Lead with one main figure per view, then give people the context to judge it. On [Overview](../apps/web/app/components/overview/overview.tsx), show “Net worth”, the amount, “Change since” with its start date and change, then “As of” with the report date. **Unknown is never zero.**

## Words, numbers and states

- **Unavailable** means a figure is missing or cannot be shown reliably. Show zero only for a known zero.
- **Partial** means the figure covers only part of the whole. Give the count (“4 of 5 accounts included”) and explain exclusions.
- **Stale** on Overview means an included balance predates the report day. Show the oldest included date separately from the time the data was read. A report can be both partial and stale.

On net worth and cash flow, use one expandable count such as “Partial: 4 of 5 accounts included”. Unsupported currencies count as exclusions. When bank transactions could not be saved, start with “Partial” and end with “some transactions missing”, even with every account included. Do the same for possible copies, with “possible copies left out”. With no known balance, show “Unavailable” for the amount and change and count zero included accounts. Keep “Stale” beside “As of” even with full coverage or a partial count. For full coverage use a neutral count without “Partial”. Open the count for the oldest included balance, read time, the other warnings and affected account names. Keep visible outside it: “Transfers to review”, accounts left out as possible copies with a link to the question, and how many transactions the owner left out, which is their choice and not a warning.

Follow Overview and Accounts for new displays.

- Write **Dec 4, 2026** with [formatTransactionDate](../apps/web/app/components/transactions/transactions.format.ts). It preserves the calendar day across time zones.
- Write **$1,234.50** with [formatExactAmount](../apps/web/app/components/charts/charts-format.ts), the source currency and `en-US`. Pass the decimal string through to preserve extra precision. The price and value of a position are the exception, because one can be worked out from the other. Use `roundAmount` for them: values to the currency's digits, prices to 6 decimals, counted after the leading zeros of a price under 1. An amount that would read as zero keeps its digits. Use tabular digits to align figures. Transactions adds a plus sign for money in, such as **+$1,234.50**. [Accounts](../apps/web/app/components/accounts/accounts.tsx) spells out debt direction with “owed” or “credit in your favor”.

Plan four states for every data view. For **loading**, show the title and reserve space for the figures immediately. Leave amounts blank. Share the placeholder between the route and [Report](../apps/web/app/components/report.tsx). Only the page announces each loading section. For **failed**, name the failed section and offer “Try again”. For **empty**, explain what would appear there after a successful request with no records. For **partial**, keep known values visible and explain gaps beside them.

## Color and contrast

Use [globals.css `@theme`](../apps/web/app/globals.css) for utilities and [palette.ts](../apps/web/app/palette.ts) for runtime colors. Keep them in sync. [brand.test.ts](../apps/web/app/brand.test.ts) checks parity, literal colors, mint use and contrast pairs. Keep color values out of components.

| Token | Use | Avoid |
| --- | --- | --- |
| `ink` | Main text, focus outlines, net line | Fading important figures |
| `ivory` | Page background, labels on dark fills | Text on light cards |
| `white` | Cards, inputs, labels on dark fills | Text on mint or ivory |
| `mint` | Backgrounds and decorative hills only | Text, borders, chart marks |
| `action` | Primary buttons, links, green hills | Income series |
| `muted` | Supporting text, placeholders, input borders, axes | Text on mint |
| `soft` | Quiet panels, loading and hover backgrounds | Text or essential edges |
| `warning` / `caution` | Warning text and edges / pale background | Failure messages or pale text |
| `error` / `danger` | Error text and edges / pale background | Ordinary spending or pale text |
| `series-primary` | Green for income and single series | Action buttons |
| `series-secondary` | Orange for spending on white cards only | Text or data marks on tinted surfaces |

Require **4.5:1** for text, including placeholders and disabled labels. Use ink on mint. Require **3:1** for chart marks, control boundaries and focus outlines. The decorative sun in [Overview](../apps/web/app/(shell)/overview/frame.tsx), the homepage and the auth preview also uses orange. It carries no data.

## Layout, type and controls

- Center content with `.wrap` at 90% of available width, capped at 1,120px. The [shell](../apps/web/app/components/shell/app-shell.tsx) places navigation on the side from 1,024px and across the top below that. At 360px, check that long names wrap and amounts stay readable.
- Use self-hosted variable Figtree for body text, forms, headings and charts, including previews. Keep existing monospace text. Use semibold (600) headings and tabular digits for amounts, quantities, percentages and dates. Next.js downloads the Latin font at build time and supplies a size-adjusted fallback.
- Group related figures in a [white card](../apps/web/app/components/charts/chart-panel.tsx) with `rounded-3xl`, a thin `border-ink/10` and `p-4 sm:p-6` to leave room for data on phones.
- Follow [Transactions styles](../apps/web/app/components/transactions/transactions.styles.ts). Notices use `rounded-2xl px-4 py-3` with a matching status border. Inputs use `rounded-xl`, white fill and a muted border. Use full pills for buttons and badges. Give buttons action labels to distinguish them from status badges.
- Give each target at least **44 × 44px** with `min-h-11` and enough width. Keep a visible 2px focus outline with 2px offset, inset where navigation could clip it.

## Charts and motion

Pair [ChartPanel](../apps/web/app/components/charts/chart-panel.tsx) with [ChartCanvas](../apps/web/app/components/charts/chart-canvas.tsx). Give every chart arrow-key navigation and an expandable table with exact values so nobody needs a pointer or color alone. Keep the table available if drawing fails. Follow [the chart definitions](../apps/web/app/components/charts/charts-views.ts) for series colors, shade unknown gaps and break lines across them.

Charts stay still. Overview figures fade in over 200 ms with no movement and appear immediately under reduced motion. Loading pulses and spinners use `motion-safe` so reduced motion suppresses them. Controls can still transition between colors.

The Overview layout keeps one decorative landscape behind the card from the route placeholder through loading, failures, retries and expanded details. On each visit the sun and three green hills rise once and the birds glide in. The ink hill stays still. Use only CSS transforms and opacity with `cubic-bezier(.16, 1, .3, 1)`. Everything settles in 3.2 seconds (3.5 seconds maximum). Keep the resting pose in the SVG and enable motion only under `prefers-reduced-motion: no-preference`. The auth preview stays still.

## Homepage

The [homepage](../apps/web/app/components/home/home.tsx) and [sign-in](../apps/web/app/components/public-frame.tsx) are the only pages without the app menu. The homepage leads with a headline, not a figure. Its landscape spans the window, ends in ink and follows the motion rules above. Text on `ink` is ivory. A main button on `ink` is a mint fill with ink text, and on `mint` it is an ink fill with white text.

The demo and the private site share it. It asks the API for nothing, so it opens fast and works while the demo is down. The four cards are [saved excerpts](../apps/web/app/components/home/excerpts.json) of real demo pages, with their dates, partial counts and gaps. They are still pictures, so the trend line has no arrow keys or table; the linked page has both. Never show a figure that the demo does not show. A [test](../tests/finance/postgres_homepage_browser.py) compares them with the demo.

## Logo

Use the Ink kit artwork and [Wordmark](../apps/web/app/components/wordmark.tsx) with accessible name “aadaa”. Preserve proportions and leave at least half a lowercase “a” of clear space on every side. Use ink on light backgrounds. On dark backgrounds the kit specifies ivory with its mint tip or solid white. Never retype the mark or use the concept board as artwork.

## Before opening a UI PR

- [ ] Capture 360px phone and desktop screenshots with made-up data only.
- [ ] Tab through controls, check focus and use chart arrows and tables.
- [ ] Check contrast on actual backgrounds, including disabled and error states.
- [ ] Enable reduced motion and verify loading and the landscape stay still.
