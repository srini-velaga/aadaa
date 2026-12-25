# 0015 · Browser sign-in

Proposed for [RKI-41](https://linear.app/rkive15/issue/RKI-41). It connects the
screens from RKI-30 to the session rules in [0004](0004-verified-sessions.md).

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
false, and an unknown address looks the same as a known one. An account without an
authenticator has to set one up first ([0020](0020-authenticator-setup.md)).

**Tokens stay in one tab.** They live in sessionStorage, so closing the tab ends
access from that browser. The session itself lasts [7 days](0004-verified-sessions.md) at most. The cost is signing in again in each new tab. Each
tab gives the Supabase client its own key, because the client otherwise sends the
whole session to every open tab. Only `@supabase/auth-js` is installed, because the
wider client can also query a database.

**The API gets only the access token.** The browser calls `/api/private/v1/…` on our
own origin with an Authorization header, and that route forwards the token, body and
content type to the API. This keeps the API closed to other origins and needs no
cookies, so another site cannot use a visitor's session. The API still checks every
request. The refresh token goes only to Supabase.

**Sign-out clears first.** Stored tokens and everything on screen go at once, also in
a duplicated tab. A late answer from Supabase cannot store the session again. Then
the API's sign-out endpoint ends the session. If the access token has expired by then,
the browser renews it first. After someone signs out, the page says the session is
over only when the API confirms it or Supabase says it no longer exists. Otherwise it
says so and offers a retry with the tokens kept in memory. A confirmed sign-out goes to the
homepage, or to Settings if there is something to say about a deletion. When the API
refuses a request for data, the page signs out and tries once, without a message, to end
the session at Supabase.

**Sign-in takes the place of a private page.** Signed out, a private address shows the
sign-in step instead of the page and the app's menu, and signing in shows that page. So no
return address is passed along that someone could point at another site. The homepage's
sign-in ends on Overview. The server can't see who is signed in, so a short script in the
homepage sends a signed-in tab to Overview before anything is drawn. The menu keeps its
place, unseen, until the browser has looked for a session ([RKI-106](https://linear.app/rkive15/issue/RKI-106)).

**Nothing is shared between sessions.** Private responses are `private, no-store`, and
private pages are rebuilt for each session. An answer that arrives after the session
changed is dropped. Signed-in filters stay out of the address bar and history. Search
text is still part of the request address, so a host's access logs can hold it.

## Not included

- Links from figures on the signed-in overview to matching transactions. The demo puts
  those filters in the address, which private pages must not do, so the signed-in
  overview links to the whole list.

## Hosted setup

Steps 1 to 4 were done on the private project on 2026-12-24, and the owner signed in with an
emailed code and an authenticator. The owner tried step 5 on 2026-12-25 and reported no
problem. Before inviting anyone:

1. Use a new Supabase project, never the demo's, and follow 0004 for the private
   login, signing key and invitations.
2. Turn off new sign-ups and turn on enrolling and verifying TOTP. Keep every other MFA
   type and passkeys off: the app shows only TOTP, so nobody would notice another one.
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
5. Duplicate a signed-in tab and keep both open past one token's life. Both tabs hold
   the same refresh token, so Supabase's reuse detection may end the session in both.

## Rollback

Unset both variables on the web server to turn sign-in off. Sessions stay valid at
Supabase until they are ended there. No data or migration is involved.
