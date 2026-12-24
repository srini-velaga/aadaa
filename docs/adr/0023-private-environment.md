# 0023 · The private environment

Proposed for [RKI-85](https://linear.app/rkive15/issue/RKI-85). It carries out the
separation that [0012](0012-hosting.md) decided. The owner chose on 2026-12-24 to start
with themselves as the only user, on free plans. The steps are in
[Private environment](../private-environment.md).

## Decision

**The same scripts, told apart by one value.** `deploy-api.sh` deploys the private
environment when it gets a Supabase publishable key, and the demo when it does not. Each
gets one database login and never the other's. The script refuses a Google project that
holds the other environment's password, so a mixed-up project name stops before anything
is built.

**The private website has no Git connection.** Vercel publishes the demo on every merge to
main. For the private one, `deploy-web.sh` uploads one commit when the owner runs it, so no
merge or setting can publish it by accident. It uploads committed files only, and refuses a
project without sign-in settings, such as the demo's.

**The signing key is read at deployment and pinned.** The script takes the public key from
Supabase over HTTPS instead of asking the owner to copy it. More than one key stops the
deployment until the owner names the current one. The API still never fetches keys while it
runs, as [0004](0004-verified-sessions.md) decided.

**Access is given by a command.** `make db-invite` shows a user's authenticators, asks, and
then maps them to a new, empty owner. It refuses a user without a confirmed email and
authenticator, which was only a written rule before.

**Two checks prove it on the real services.** `check_private.py` signs in two test users
through the real API and tries to reach each other's data. It works as the administrator,
who can make sign-in codes without sending email, because Resend's free plan sends only to
the owner. `check_separate.py` compares both Google projects and both websites. Neither
prints a password.

## Alternatives

- **One Vercel project with a private branch.** Rejected, because one wrong branch setting
  would put private settings on the public site.
- **A Git connection with automatic publishing turned off.** Vercel reads that from
  `vercel.json`, which both websites share.
- **Setting up Supabase with its management API.** It would save clicks, but its token also
  controls the demo's project. The check reads the settings that matter instead.

## Consequences

- The secret key used by the check can manage every sign-in user, so the guide has the
  owner delete it after each use.
- The demo and this environment use both of Supabase's free projects. There is no staging.
- The API's address is public, as the demo's is. Every private endpoint checks the session
  itself.
- Pages that only know the demo's data show it as unavailable until
  [RKI-86](https://linear.app/rkive15/issue/RKI-86).
- The nightly backup is [RKI-90](https://linear.app/rkive15/issue/RKI-90) and the bank worker
  [RKI-91](https://linear.app/rkive15/issue/RKI-91). No real data goes in before
  [RKI-92](https://linear.app/rkive15/issue/RKI-92).

## Rollback

There is no migration, and the demo's settings are the same as before. Reverting the change
leaves a deployed private environment running. The guide says how to take it offline.
