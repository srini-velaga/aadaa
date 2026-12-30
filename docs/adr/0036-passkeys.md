# 0036 · Signing in with a passkey

Proposed for [RKI-175](https://linear.app/rkive15/issue/RKI-175). Typing two codes at every
sign-in was tedious. The owner chose passkeys on 2026-12-26, with the codes as the fallback,
and no robot check in front of the sign-in. On 2026-12-29 they added [one](0060-robot-check.md).

## Decision

**One touch instead of two codes.** A passkey is a key that a phone, a computer or a password
manager keeps. It signs only after the device has recognized the person by face, fingerprint
or PIN, and only for our own address, so a copied website gets nothing. That is two factors in
one step: the device, and the person. Nobody has to have one. The email code and the
authenticator code of [0015](0015-browser-sign-in.md) and [0020](0020-authenticator-setup.md)
keep working, and an account without an authenticator still has to set one up first.

**Supabase keeps the passkeys, and our API checks them again.** Two of Supabase's rules are
weaker than ours. It accepts a signature without proof that the device recognized the person.
And any full session may add a passkey there, also a stolen one, which would then open new
sessions after all others were ended. So a passkey session opens no data by itself:

| Step | Supabase | Our API |
| --- | --- | --- |
| Add | Stores the public key | `POST /v1/me/passkeys` allows it, with a new authenticator code as in [0022](0022-export-and-deletion.md#a-new-code-for-each-action) |
| Sign in | Checks the device's answer and opens a session | `POST /v1/auth/passkey` checks the same answer with the public key of a passkey that was allowed, and that the device recognized the person |
| Any other request | | Refuses a passkey session that has not passed that step |
| Remove | Deletes the public key | `DELETE /v1/me/passkeys/{id}` comes first and ends every session that this passkey opened, at once |

The rule about the authenticator holds here too: it must be older than the session. A new
person therefore signs in once more after the first setup before they can add a passkey, and
the page says so instead of asking the device.

**An answer counts once.** Supabase makes the challenge and deletes it when it is used, so our
API can't compare it. It stores a hash of what was signed, which holds the challenge, and never
accepts it twice. A hash of the signature would not do, because anyone can turn a signature
into a second one that is also right.
The browser puts our address into what is signed, and Supabase checks the address, so our API
doesn't need to know it.

**What a passkey does not do.** Exports, disconnecting a bank, deleting the account and adding
another passkey still need a new authenticator code. A session ends after 30 minutes without
use and after 7 days, like any other.

**The browser stores the session last.** It asks Supabase with a client that stores nothing.
Only after our API has accepted the answer does the session go where all tabs find it. If the
API refuses, the browser ends the session at Supabase and says what to do.

**Off unless `PASSKEYS=on`** in the web server's environment. Without it no page offers them.
The API needs no setting, because it accepts only passkeys that were allowed.

## What is stored

| Table | Content |
| --- | --- |
| `auth.webauthn_credentials`, at Supabase | The public key, a name such as the password manager's, and when it was added and last used |
| `passkeys` | The ID of each passkey that its owner allowed, and when |
| `passkey_sessions` | Which passkey opened which session, when, and the hash of what was signed |

The face, the fingerprint and the private key never leave the device. `passkeys` is part of an
export. All of it goes with the account, and a removed passkey takes its rows with it. The
[activity log](0031-activity-log.md) records `passkey_added` and `passkey_removed`.

## Limits

- Supabase calls its passkeys a beta. If it changes them, the codes still work. Setting
  `PASSKEYS` to `off` hides them.
- **A passkey belongs to one address.** After a move from the vercel.app address to a domain of
  our own, every passkey has to be set up again. The codes keep working through that.
- Whoever can unlock the device, or the password manager that shares the passkey between
  devices, can sign in. People who share a phone's PIN should not add one.
- To Supabase a passkey is one step, not two. When someone enters an authenticator code, it
  ends their other sessions with only one step, so a passkey session on another device ends
  too, and they sign in there again. Sessions opened with both codes stay.
- Someone who has just added a backup authenticator has to sign in again before they add a
  passkey, because Supabase names only the authenticator that a session used last.
- Removing a passkey here doesn't delete it on the device, which may go on offering it. It
  opens nothing.
- If our API can't be reached while one is added, the browser removes it again. If that fails
  too, it stays in the list as not finished and can be removed there.

## Alternatives

- **Trust Supabase's session alone.** Rejected for the two reasons above.
- **Keep everything about passkeys ourselves.** Our own challenges and keys would need our own
  sessions too, and every private request relies on Supabase's.
- **Stay signed in for longer.** Rejected, because an unlocked computer would show the money.
- **A robot check** (Cloudflare Turnstile) in place of a code. It proves that a person signs in,
  not which one. As an addition it is in [0060](0060-robot-check.md).

## Rollout

The privacy page must name passkeys first.

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0022. It adds two empty tables and lets a confirmation be for a passkey.
3. Logins from before 0022 need new rights. Run these as an administrator, for example in
   Supabase's SQL editor. New logins have them already. First the API's login:

```sql
CREATE OR REPLACE VIEW finance_auth.passkeys WITH (security_barrier=true) AS
SELECT id, credential_id, public_key FROM auth.webauthn_credentials
WHERE user_id = nullif(current_setting('finance.subject', true), '')::uuid;
GRANT SELECT ON finance_auth.passkeys TO finance_private;
GRANT SELECT, INSERT (owner_id, id), DELETE ON public.passkeys TO finance_private;
GRANT SELECT, INSERT (owner_id, session_id, passkey_id, proof)
    ON public.passkey_sessions TO finance_private;
```

   Then the worker's, which deletes accounts:

```sql
GRANT SELECT (owner_id), DELETE ON public.passkeys TO finance_worker;
CREATE POLICY worker_erases ON public.passkeys AS RESTRICTIVE
    FOR DELETE TO finance_worker
    USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = passkeys.owner_id
    ));
GRANT SELECT (owner_id), DELETE ON public.passkey_sessions TO finance_worker;
CREATE POLICY worker_erases ON public.passkey_sessions AS RESTRICTIVE
    FOR DELETE TO finance_worker
    USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = passkey_sessions.owner_id
    ));
```

4. Deploy the worker, then the API, then the website.
5. In Supabase, turn passkeys on as in [the guide](../private-environment.md#passkeys),
   and set `PASSKEYS` to `on` for the website and publish it again.
6. Run `make check-private`. It adds a made-up passkey for a test user and proves that it opens
   nothing before a code has allowed it, and nothing after it was removed.
7. By hand, as yourself: add one on the phone, sign out, sign in with it, and remove it.

The older API works with the new tables. The new one answers 503 to every signed-in request
without them. The hosted demo needs nothing.

## Rollback

Set `PASSKEYS` to `off` and publish the website, then turn passkeys off in Supabase. To go
further back, deploy the older API and worker, which refuse every passkey session. The tables
can stay, because they go with their owner. `make db-rollback` at 0022 deletes which passkeys
were allowed, so everyone has to add theirs again.
