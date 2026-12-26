# 0020 · Authenticator setup and recovery

Accepted for [RKI-64](https://linear.app/rkive15/issue/RKI-64). It adds to
[0015](0015-browser-sign-in.md), which left setup and recovery out. The owner chose the
recovery path on 2026-12-24.

## Decision

**Setup is part of the first sign-in.** After the email code, an account without an
authenticator gets a QR code and a key, and has to enter a code from the app. Until
then the session opens no private data. Supabase refuses to add an authenticator at
this level once the account has a confirmed one, so an email code alone can never
replace it.

**A backup first, then the owner.** People can add one backup authenticator on another
device. Either one signs them in. If both are lost, the owner confirms who the person is
by phone or video and resets them, following the
[deployment guide](../deployment.md#reset-a-lost-authenticator). A passkey that
the person still has signs them in too ([0036](0036-passkeys.md)), but it can't replace an
authenticator. Nothing in the app can
reset one, and the MFA screen says who to contact.

**Changes need a fresh code.** Adding a backup needs a code from a current
authenticator. Removing one needs a code from the one that stays, which proves that the
person can still sign in. Removing one first signs out every other device, because a lost
device may still be signed in. If that fails, nothing is removed and the person can try
again. The page enforces the fresh code, not Supabase, so this
protects an unattended screen and not a stolen token.

**The setup key stays in memory.** It is shown only when asked for. It is never stored,
logged or sent to our server, and it goes when the person confirms, leaves or reloads.
Supabase creates it and its responses are requested with `no-store`. An unfinished setup
cannot be shown again, so starting again replaces it. Cancelling a backup deletes it,
because Supabase would let anyone with that key and an email code confirm it.

## Alternatives

- **Reset by email.** Rejected, because a stolen mailbox would then open everything.
- **Recovery codes.** Supabase has them, but its client library still marks them as
  [experimental](https://github.com/supabase/supabase-js/pull/2846) and not yet
  available to all projects. Consider them again when they are.
- **Only an owner reset.** Rejected, because every lost phone would need the owner.

## Limits

First-time setup trusts the mailbox, for a new person and after a reset. The guide
therefore has the owner stay in touch until setup is done, and give a new person access
to data only afterwards.

Closing the tab or signing out during a backup's setup leaves it unfinished at Supabase
until the next accepted code. Someone who saw that key and can read the mailbox could
confirm it. If Cancel fails, the page says so and offers to try again.

Adding or removing an authenticator replaces the refresh token. All tabs of the browser
read the new one from the same place ([0015](0015-browser-sign-in.md)).

## Check on a real project

The tests use a pretend server that follows
[the rules in Supabase's code](https://github.com/supabase/auth/blob/master/internal/api/mfa.go).
Before inviting anyone, do these. On 2026-12-24 `make check-private` passed the third and the
session part of the fifth on the real project. On 2026-12-25 the owner went through the
others by hand and reported no problem. A reset together with a person is still open.

1. Set up with a real app by scanning, by the link on a phone and by typing the key.
2. Add a backup, sign in with each, then remove one while it is signed in elsewhere. The
   other device should lose access on its next request.
3. Try to add an authenticator with only an email code on an account that has one. It
   should be refused.
4. Leave setup open for ten minutes, then confirm. A new QR code should appear if
   Supabase dropped the old one.
5. Run the reset, and check that the SQL editor may delete from both tables and that the
   old session stops at once.
6. Check that the emails about added and removed MFA methods arrive.

## Rollback

Revert the change. Authenticators that people added keep working, because the MFA step
accepts any of them. New people would again need an administrator. There is no migration.
