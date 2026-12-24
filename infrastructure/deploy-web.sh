#!/bin/sh
# Publish the private website from the current commit. See docs/private-environment.md.
# Its Vercel project has no Git connection, so this is the only way it changes. The
# demo website updates itself from main and is refused here, because it has no sign-in.
set -eu

if [ "$#" -ne 2 ]; then
    echo "usage: $0 VERCEL_PROJECT WEBSITE_ADDRESS" >&2
    exit 2
fi
project=$1 site=${2%/}
vercel() { npx --yes vercel@69.10.0 "$@"; }

if [ -n "$(git status --porcelain)" ]; then
    echo "Commit or discard local changes first, so the website matches its commit." >&2
    exit 1
fi
if ! vercel env ls --environment production --project "$project" | grep -q SUPABASE_ISSUER; then
    echo "$project has no SUPABASE_ISSUER, so it is not set up as the private website." >&2
    exit 1
fi

# Upload the committed files only, never a settings file that lies beside them.
source=$(mktemp -d)
trap 'rm -rf "$source"' EXIT
git archive HEAD | tar -x -C "$source"
commit=$(git rev-parse --short=12 HEAD)
vercel deploy "$source" --prod --yes --project "$project" --meta "commit=$commit"

# A made-up session must travel through the website to the API and be refused there.
page=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 "$site/sign-in")
signed_out=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 \
    -H "Authorization: Bearer invalid" "$site/api/private/v1/accounts")
if [ "$page $signed_out" != "200 401" ]; then
    echo "Expected 200 for /sign-in and 401 without a session, got $page and $signed_out." >&2
    exit 1
fi
echo "Published $commit at $site"
