# 0035 · What the browser may load and contact

Proposed for [RKI-148](https://linear.app/rkive15/issue/RKI-148). The browser holds the
session, so injected code or a bad package could send it anywhere. Now the browser refuses
to run code that we didn't send and to contact hosts that we don't use.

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

- **Scripts inside a page need its nonce,** a random value that is new for each answer.
  Next.js adds it to its own. A script of ours needs `nonce` from the `x-nonce` header, as on
  the homepage. Without `'strict-dynamic'`, a script that is allowed can't bring in others.
- **No page is built ahead of time,** because it could not have a nonce. The root layout says
  so for all of them. Every page people use was already built for each request.
- **Styles inside a page are allowed.** Our charts and Plaid's window set them. They can't
  run code, and what they could load is limited too.
- **The API's answers** get a policy that allows nothing, from `next.config.mjs`.

## Limits

- Plaid's own script can still read the page. Plaid does not give it a fixed version, so we
  can't pin it.
- Injected code that got past this could still send something to an allowed host, or open
  another page with it in the address. It could also act on our own API while the page is
  open.
- A bad package that is built into our code runs, but reaches only the allowed hosts.
- The browser reports to nobody what it refused. It shows it in its console.

## Adding a host

Change `apps/web/app/content-security-policy.ts` and its test. A new company that gets data
is a decision for the owner. `postgres_script_policy_browser.py` opens every page and fails
on anything that was refused, so a new page belongs in its list. Playwright's
`wait_for_function` fails on our pages, because it uses `eval`. Use `wait_until`.

## Checked

Plaid's real script opened its window under this policy on 2026-12-26, with a made-up token.
Not tried: a whole bank sign-in, a bank's own page, and Safari. Do these on the private site
after its first update with this policy.

## Rollback

Go back to the version before. Nothing is stored.
