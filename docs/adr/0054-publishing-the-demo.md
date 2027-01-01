# 0054 · Publishing the demo's API from GitHub

Accepted for [RKI-58](https://linear.app/rkive15/issue/RKI-58). The steps are in the
[deployment guide](../deployment.md#updates).

## Decision

When a merge to main changes the API, the [workflow](../../.github/workflows/deploy-demo.yml)
publishes it to the demo in two parts. The private environment is still updated by hand.

1. **Try it.** After CI passed on main, GitHub builds the new version and the live one. A
   temporary database starts where the hosted one did and gets every later migration. Both
   versions have to answer on every demo address there. The new one is then uploaded to an
   address of its own, with no visitors.
2. **Publish it, after the owner approves.** The demo's database is migrated, the new version
   is checked on it, and the visitors move over. If the check at the public address fails,
   they move back at once.

Going back never touches the database, so a migration must leave the live version working.
Part 1 tries exactly that.

Old images are deleted, and any number of versions can wait for an approval. Part 1 therefore
marks the images of the live version and of the one before it, and the
[cleanup](../../infrastructure/image-cleanup.json) keeps marked images
([RKI-263](https://linear.app/rkive15/issue/RKI-263)). In part 2 the version that visitors
leave gets a tag at Cloud Run first, because Google drops its own copy of a version without
visitors or a tag. If going back is still not possible, the release succeeds and says so.

## Who can publish

GitHub has no Google key. For each run it proves who it is, and Google lets in only this
workflow file as it is on main. It names the repository and its owner by their numbers, which
a renamed or copied repository does not get. A pull request, also one from a fork, runs with
another file, branch or event and is refused.

The account behind it can upload images, publish this one service, and read the demo's
certificate and administrator password. That password is needed for migrations and opens only
made-up data. It cannot change who has access to anything, and has no rights on the private
environment, which is another Google project.

## Alternatives and consequences

- **A permanent staging copy** needs a third database. Supabase's free plan allows two active
  projects, which the demo and the private environment use. A temporary database costs
  nothing. It is not Supabase, so what only Supabase does shows up in part 2, before any
  visitor moves.
- **OpenTofu** would describe a handful of settings that rarely change, and would need a
  place to keep its state. One [script](../../infrastructure/setup-github-deploy.sh) that can
  be repeated sets them up instead.
- **Publishing without an approval** was left for later. The owner can remove the rule from
  the `demo` environment on GitHub.
- The website updates at the merge and the API only after the approval. So a website change
  still has to work with the API before it.
