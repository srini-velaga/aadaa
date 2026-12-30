# 0015 · Browser sign-in

Proposed for [RKI-41](https://linear.app/rkive15/issue/RKI-41). It connects the
screens from RKI-30 to the session rules in [0004](0004-verified-sessions.md).
[RKI-128](https://linear.app/rkive15/issue/RKI-128) replaced the rule that a sign-in
stays in one tab. The owner accepted that change for tabs of one browser only, and chose
the limit of 30 minutes, on 2026-12-25.

## Decision

**Off unless configured.** Sign-in needs SUPABASE_ISSUER and
SUPABASE_PUBLISHABLE_KEY in the web server's environment, the same names and values
the API uses. Without both there is no sign-in page, no private route and no link to
either. A partial or unsafe pair, such as a secret key, stops the web app with an
error. The public demo sets neither. A deployment with sign-in shows private
data on every page and never falls back to demo data.

**Email code, then authenticator code.** The existing screens collect no password, so
people enter a code sent by email and then one from their authenticator app. A code
was chosen over a link because a link puts tokens in an address and opens in another
tab. The owner chose codes over a password on 2026-12-24. `shouldCreateUser` is
false, and an unknown address looks the same as a known one on our pages, also when a
code is asked for too often or the project has sent its hourly number of emails. The page
therefore says what to do if no code comes. An account without an authenticator has to set
one up first ([0020](0020-authenticator-setup.md)). A passkey can take the place of both codes
([0036](0036-passkeys.md)). Cloudflare can check first that a person asks
([0060](0060-robot-check.md)).

**Tabs of one browser share a finished sign-in.** Its tokens live in localStorage, where
every tab of our own address can read them, and no other site can. A half-finished
sign-in stays in its tab's sessionStorage and moves over once the authenticator code is
accepted. When another tab signs in, signs out or is replaced by someone else, each tab
follows at once and drops what it showed. Another browser, a private window and the demo
share nothing. Each tab gives the Supabase client its own key, because the client
otherwise also sends the whole session around by itself, unfinished ones too. It also makes
a new client for each session, so that work begun for one person can't go on with the next
person's session. Only
`@supabase/auth-js` is installed, because the wider client can also query a database.

**30 minutes without use sign everyone out.** A press, a key or scrolling in any tab
counts as use. Background requests and renewed tokens don't. Two minutes before the end
every tab asks whether someone is still there, and then only that window's button or
Escape counts. The time of the last use is stored beside the tokens. It is checked before a
stored session is used and once a second, not with one long timer, because a timer stops
while a computer sleeps. A missing time or one in the future counts as too late.
The tab that notices also ends the session at Supabase, and tries again for about 20
minutes if it can't, as when a computer wakes without a network. An unfinished sign-in ends
after 30 minutes without use of its own tab, because a setup key can be on the screen.
That also ends it in a copy of the tab. The time of that use is stored too, for a tab that
is reloaded or restored.

**One tab at a time changes the tokens.** Supabase
[ends a session](https://supabase.com/docs/guides/auth/sessions) when a refresh token is
used again more than about ten seconds later. Renewing, and entering a code, therefore
wait for a lock that all tabs share, and a tab that waited uses what the other one got.
After ten seconds it goes ahead, in case the browser paused the tab with the lock.

**The API gets only the access token.** The browser calls `/api/private/v1/…` on our
own origin with an Authorization header, and that route forwards the token, body and
content type to the API. This keeps the API closed to other origins and needs no
cookies, so another site cannot use a visitor's session. The API still checks every
request. The refresh token goes only to Supabase.

**Sign-out clears first.** Stored tokens and everything on screen go at once, in every
tab. A late answer from Supabase cannot store the session again. Then
the API's sign-out endpoint ends the session. If the access token has expired by then,
the browser renews it first. After someone signs out, the page says the session is
over only when the API confirms it or Supabase says it no longer exists. Otherwise it
says so and offers a retry with the tokens kept in memory. It starts without asking first. A
confirmed sign-out goes to the sign-in page, which says so once, unless there is something
to say about a deletion ([RKI-255](https://linear.app/rkive15/issue/RKI-255)). When the API
refuses a request for data, as for a session that it finds too old, every tab signs out and
says that the session ended. Someone whose sign-in is complete, but who has not been given
their accounts yet, reads that instead, in the tab that asked. Nothing signs in again by itself.
The page also ends the session at Supabase, without a message if it can't. Tabs tell each
other the reason for the end through localStorage, where it isn't kept. A tab that missed it
says that the session ended.

**Sign-in takes the place of a private page.** Signed out, a private address shows the
sign-in step instead of the page and the app's menu, and signing in shows that page. So no
return address is passed along that someone could point at another site. The homepage's
sign-in ends on Overview, and so does its address for someone who is signed in. Only a first
setup ends on a page of its own, because someone who has not been given their accounts yet
would be signed out anywhere else. The server can't see who is signed in, so a short script in the
homepage sends a signed-in browser to Overview before anything is drawn. The menu keeps its
place, unseen, until the browser has looked for a session ([RKI-106](https://linear.app/rkive15/issue/RKI-106)).

**Nothing is shared between sessions.** Private responses are `private, no-store`, and
private pages are rebuilt for each session. An answer that arrives after the session
changed is dropped. Signed-in filters stay out of the address bar and history. Search
text is still part of the request address, so a host's access logs can hold it.

## Limits

- Closing a tab or the browser no longer ends access. Someone who opens the same browser
  profile within 30 minutes of the last use gets in without a code.
- The 30 minutes are kept by the browser. They don't stop someone who copied the tokens,
  or who can change the computer's clock. Supabase's own limit needs its paid plan.
- If the browser stays closed, the tokens stay on its disk, and the session stays open at
  Supabase, until the site is opened again there. If it can't be ended at Supabase before
  that tab closes, only the browser's copy goes. An access token ends by itself, by default after an hour, but a
  refresh token does not. The API refuses the session after
  [7 days](0004-verified-sessions.md) in any case.
- After a sleep past the limit, a page can show for up to a second before it clears.
- What happens inside Plaid's window doesn't count as use, because the page can't see it.
- Exports, disconnecting a bank and deletion still ask for a new authenticator code
  ([0022](0022-export-and-deletion.md)).

## Not included

- Filters in the address of a private page. The demo puts them there. Where people sign in, a
  figure hands its filters to Transactions [in the memory of the
  tab](<../../apps/web/app/(shell)/transactions/handover.ts>), once and for the same session.

## Hosted setup

Steps 1 to 4 were done on the private project on 2026-12-24, and the owner signed in with an
emailed code and an authenticator. Steps 5 and 6 are open since RKI-128. Before inviting
anyone:

1. Use a new Supabase project, never the demo's, and follow 0004 for the private
   login, signing key and invitations.
2. Turn off new sign-ups and turn on enrolling and verifying TOTP. Keep every other MFA
   type off: the app shows only TOTP, so nobody would notice another one. Passkeys stay off
   until [0036](0036-passkeys.md#rollout) says so.
   Turn on the emails that tell people when an MFA method is added or removed. Keep
   **Confirm email** and **Secure email change** on, and phone and every other sign-in
   method off. Otherwise a stolen session could move the account to another address or
   number and sign in with that.
3. Add a custom SMTP sender. Supabase's own sends
   [two messages an hour, to the project's team only](https://supabase.com/docs/guides/auth/auth-smtp),
   and new free projects
   [cannot edit templates](https://supabase.com/changelog/46599-changes-to-email-template-customisation-on-free-tier)
   without one. Put `{{ .Token }}` in the **Magic link or OTP** template in place of
   the link. An address that was never confirmed may get the **Confirm sign up**
   template instead, so give it the code too. Change both subjects as well, because the
   default ones do not mention a code.
4. Set the two variables on the web server and the API.
5. Open a second tab and keep both visible, in two windows, past one token's life. Both
   should stay signed in. Try it in Safari too. The owner's check on 2026-12-25 was of a
   duplicated tab, before tabs shared a sign-in. On a phone, also go back to a tab that was
   left for longer than 30 minutes while another one was in use.
6. Leave the site alone for 28 minutes to see the warning, and for 30 to be signed out.
   Then sign in, let the computer sleep for more than 30 minutes, and open it again.

## Rollback

Unset both variables on the web server to turn sign-in off. Sessions stay valid at
Supabase until they are ended there. No data or migration is involved. Going back to a
version from before RKI-128 asks everyone to sign in again and leaves their tokens
unused in localStorage, so ask them to sign out first.
