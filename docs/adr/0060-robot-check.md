# 0060 · A robot check at sign-in

For [RKI-163](https://linear.app/rkive15/issue/RKI-163), on top of
[browser sign-in](0015-browser-sign-in.md) and [passkeys](0036-passkeys.md). The owner chose on
2026-12-29 to add it. The guide has [the setup](../private-environment.md#robot-check).

## Decision

**Cloudflare Turnstile, checked by Supabase.** Supabase knows Turnstile and hCaptcha. Once it is
on there, Supabase sends no code and begins no passkey sign-in without a token that Cloudflare
gave the page. The check has to be at Supabase, because its address and publishable key are
public, so a check on our own page or API could be passed by.

**People do as little as possible.** The widget is **Managed** and the page shows it only when
Cloudflare wants an answer (`interaction-only`). Mostly nothing is seen. Otherwise there is one
box to tick, and the page says so and scrolls to it. The other two modes never ask, but someone
who is taken for a robot by mistake then has no way to show otherwise. The mode is a setting at
Cloudflare and needs no change here.

**Passkeys need it too.** Supabase has one setting for everything that starts a sign-in, and
[beginning with a passkey](https://github.com/supabase/auth/blob/master/internal/api/api.go) is
part of it. Leaving passkeys out would need Supabase's secret key on our own server, which can do
far more than that. So the page gets a token first, and then the device asks as before. Entering
the codes, renewing a session, adding a passkey and confirming an export or a deletion need none.

**Nothing from Cloudflare loads before that.** The script comes with the first press on one of the
sign-in buttons, never on opening the page and never on the demo. Each token works once, so
asking for another code gets a new one.

**It needs configuring,** like sign-in itself. The website needs `TURNSTILE_SITE_KEY`. Without it no request, address
or word on the page changes. The longer secret key in its place stops the web app with an error.
The [content policy](0035-content-security-policy.md) allows Cloudflare's address only then.

## Limits

- If Cloudflare can't be reached, or a content blocker stops it, nobody can start a sign-in on
  that device. The page says so and offers a retry. People who are signed in notice nothing.
- Cloudflare handles the internet address and technical details of the browser, and uses them
  to improve its check. The [privacy page](../../apps/web/app/privacy/policy.tsx) says so.
- A tab that was open before the setup knows nothing of the check. It asks for a reload.
- It asks for a person, not for the right one. The limits on emails and attempts at Supabase stay.
- Safari before 17.4 lets a page ask for a passkey only soon after a press, or once per page. If
  the check takes long, a second press may be needed there.

## Checks

- [A test](../../tests/finance/postgres_private_environment.py) runs `make check-private` against
  Supabase's own server with the check on: both ways in are refused without a token, and the rest
  works as before.
- [A browser test](../../tests/finance/postgres_script_policy_browser.py) has a stand-in for
  Cloudflare's script ask a question, and sees the token arrive with the request.

## Rollback

Turn the setting off in Supabase first, and only then remove `TURNSTILE_SITE_KEY` and publish. No
data or migration is involved.
