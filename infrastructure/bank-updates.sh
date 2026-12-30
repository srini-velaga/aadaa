#!/bin/sh
# Turn everything about banks on or off in the private environment. Saved data stays,
# and so does the site. See docs/bank-updates.md.
set -eu

if [ "$#" -ne 2 ] || { [ "$1" != on ] && [ "$1" != off ]; }; then
    echo "usage: $0 on|off GOOGLE_PROJECT" >&2
    exit 2
fi
region=${REGION:-us-east5}
export CLOUDSDK_CORE_PROJECT="$2" CLOUDSDK_CORE_DISABLE_PROMPTS=1
schedule="bank-sweep --location us-east4"
queue="bank-refresh --location us-east4"

# The API offers bank links only while it has these settings. It keeps them when a newer
# version is deployed.
api() { gcloud run services update aadaa-api --region "$region" "$@"; }

# After a rollback Cloud Run keeps sending visitors to the older version, which has the
# settings it was made with.
# Inside a trap, a bare return in bash gives back the status from before the trap.
uses_latest() {
    gcloud run services describe aadaa-api --region "$region" --format json | python3 -c '
import json, sys
status = json.load(sys.stdin)["status"]
serving = {t["revisionName"] for t in status["traffic"] if t.get("percent")}
sys.exit(serving != {status["latestReadyRevisionName"]})' && return 0
    echo "The API is held at an older version, so this did not reach it. Run:" >&2
    echo "gcloud run services update-traffic aadaa-api --region $region --project $CLOUDSDK_CORE_PROJECT --to-latest" >&2
    return 1
}

# Google may refuse to pause a paused schedule, or to resume one that runs.
# shellcheck disable=SC2086
schedule_is() {
    [ "$(gcloud scheduler jobs describe $schedule --format 'value(state)')" = "$1" ]
}

# shellcheck disable=SC2086
off() {
    # Try every part, even if one fails.
    failed=
    schedule_is PAUSED || gcloud scheduler jobs pause $schedule || failed="$failed schedule"
    gcloud tasks queues pause $queue || failed="$failed queue"
    # BANK_TOKEN_KEYS is the key that was used before the one at Google.
    api --remove-env-vars PLAID_ENV,PLAID_WEBHOOK_URL,BANK_TOKEN_KMS_KEY \
        --remove-secrets PLAID_CLIENT_ID,PLAID_SECRET,BANK_TOKEN_KEYS &&
        uses_latest || failed="$failed API"
    if [ -n "$failed" ]; then
        echo "NOT everything is off. Still to do:$failed. Run this again." >&2
        return 1
    fi
}

if [ "$1" = off ]; then
    off
    echo "Bank updates and new links are off. An update that is running ends within 10 minutes."
    echo "Deleting an account, ending access at a bank and changed answers about possible copies"
    echo "also wait until this is on again."
    exit
fi

# Anything that fails from here on, or stops this script, leaves everything off.
finished=
undo() {
    if [ -z "$finished" ]; then
        trap - EXIT
        # A second Ctrl-C must not interrupt this.
        trap '' HUP INT TERM
        echo "It could not be turned on. Turning everything off again." >&2
        off || true
        exit 1
    fi
}
trap undo EXIT
trap 'exit 1' INT TERM
# The window was closed, so writing to it would fail and end this too early.
trap 'exec >/dev/null 2>&1; exit 1' HUP

number=$(gcloud projects describe "$2" --format 'value(projectNumber)')
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
# shellcheck disable=SC2086
{
    gcloud tasks queues resume $queue
    schedule_is ENABLED || gcloud scheduler jobs resume $schedule
    # Prove that the schedule can sign in and that the worker reaches the database.
    gcloud scheduler jobs run $schedule
}
# The answer can take minutes to appear in Google's log.
echo "Waiting up to five minutes for the worker's answer."
answer=
for _ in $(seq 60); do
    sleep 5
    # One failed look at the log is no answer yet.
    answer=$(gcloud logging read "resource.type=cloud_run_revision AND
        resource.labels.service_name=aadaa-worker AND
        httpRequest.requestUrl:\"/tasks/sweep\" AND timestamp>=\"$since\"" \
        --limit 1 --format 'value(httpRequest.status)') || answer=
    [ -z "$answer" ] || break
done
if [ "$answer" != 204 ]; then
    echo "The worker answered ${answer:-nothing} instead of 204." >&2
    exit 1
fi
api --update-env-vars "PLAID_ENV=production,PLAID_WEBHOOK_URL=https://aadaa-webhooks-$number.$region.run.app/webhooks/plaid,BANK_TOKEN_KMS_KEY=projects/$2/locations/$region/keyRings/aadaa/cryptoKeys/bank-tokens" \
    --update-secrets "PLAID_CLIENT_ID=plaid-client-id:latest,PLAID_SECRET=plaid-secret:latest"
uses_latest
finished=yes
echo "Bank updates and new links are on."
