# 0035 · What the browser may load and contact

Proposed for [RKI-148](https://linear.app/rkive15/issue/RKI-148). The browser holds the
session, so injected code or a bad package could send it anywhere. Now the browser refuses
to run code that we didn't send, and our pages can't load from or send requests to hosts that
we don't use. That closes the easy ways out, not [all of them](#limits).

## The policy

`apps/web/proxy.ts` sends a `Content-Security-Policy` with every page.

| What | Demo | With sign-in |
| --- | --- | --- |
| Scripts | Our own | Also `cdn.plaid.com/link/v2/stable/link-initialize.js` |
| Connections | Our own | Also this environment's Supabase project, `production.plaid.com` and `sandbox.plaid.com` |
| Frames | None | `cdn.plaid.com` |
| Pictures | Our own, and `data:` | Also `cdn.plaid.com` |

The hosts for Plaid are exactly the ones in
[its documentation](https://plaid.com/docs/link/web/#csp-directives). Only the API knows
whether Plaid runs in Sandbox or production, so both are allowed.

With the [robot check](0053-robot-check.md) set up, scripts and frames may also come from
`challenges.cloudflare.com`, as in
[Cloudflare's documentation](https://developers.cloudflare.com/turnstile/reference/content-security-policy/).

- **Scripts inside a page need its nonce,** a random value that is new for each answer.
  Next.js adds it to its own. A script of ours needs `nonce` from the `x-nonce` header, as on
  the homepage. Without `'strict-dynamic'`, a script that is allowed can't bring in others.
- **No page is built ahead of time,** because it could not have a nonce. The root layout says
  so for all of them. Of the pages people use, only the privacy policy was built ahead.
  Next.js's own page for a failed server still is, and it works without its scripts.
- **The `/preview` pages check for themselves** that they are hidden on Vercel. They used to
  be fixed 404 pages, and a layout can be skipped by a request made for that.
- **Styles inside a page are allowed.** Our charts and Plaid's window set them. They can't
  run code, and what they could load is limited too.
- **The API's answers and our code's files** get a policy that allows nothing, from
  `next.config.mjs`. Without one, code could open such a file as a window of ours that has
  no limits.

A second header, `Cross-Origin-Opener-Policy: same-origin-allow-popups`, stops a page that
opened aadaa in a new tab from sending that tab to another address later. The stricter
`same-origin` could cut off a bank's own page from Plaid's window.

## Limits

- Plaid's own script can still read the page. Plaid does not give it a fixed version, so we
  can't pin it. The same goes for Cloudflare's, which stays in the tab after a sign-in until
  the page is loaded again.
- A bad package that is built into our code still runs. The policy stops its ordinary
  requests to other hosts. It can still go to another page with the session in the address,
  connect to any host with WebRTC, send something to an allowed host, or use our own API while
  the page is open. Browsers offer no policy that closes all of these. The same goes for
  injected code that gets past this one.
- The browser reports to nobody what it refused. It shows it in its console.

## Adding a host

Change `apps/web/app/content-security-policy.ts` and its test. A new company that gets data
is a decision for the owner. `postgres_script_policy_browser.py` opens every page and fails
on anything that was refused, so a new page belongs in its list. Playwright's
`wait_for_function` fails on our pages, because it uses `eval`. Use `wait_until`.

## Checked

Plaid's real script opened its window under this policy on 2026-12-26, with a made-up token.
Whole sign-ins on the private site, also in Safari, are in
[ADR 0021](0021-linking-a-bank.md#not-covered-yet).

## Rollback

Go back to the version before. Nothing is stored.
