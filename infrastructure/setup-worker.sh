#!/bin/sh
# Create the accounts, secrets, key and queue of the bank worker, once for the private
# environment. Safe to repeat. See docs/bank-updates.md.
set -eu

if [ "$#" -ne 1 ]; then
    echo "usage: $0 GOOGLE_PROJECT" >&2
    exit 2
fi
region=${REGION:-us-east5}
export CLOUDSDK_CORE_PROJECT="$1" CLOUDSDK_CORE_DISABLE_PROMPTS=1
domain="$1.iam.gserviceaccount.com"
# Neither the queue nor the schedule is sure to be offered where the services run.
tasks_region=us-east4

if ! gcloud secrets describe private-db-password >/dev/null; then
    echo "$1 is not the private environment. Nothing was changed." >&2
    exit 1
fi

gcloud services enable cloudtasks.googleapis.com cloudscheduler.googleapis.com \
    cloudkms.googleapis.com
for account in aadaa-worker aadaa-webhooks aadaa-invoker; do
    gcloud iam service-accounts describe "$account@$domain" >/dev/null 2>&1 ||
        gcloud iam service-accounts create "$account"
done

# Ask for each value that is not stored yet. It is not shown, and only gcloud's
# standard input receives it.
trap 'stty echo 2>/dev/null || true' EXIT
trap 'exit 1' INT TERM
for secret in worker-db-password webhook-db-password plaid-client-id plaid-secret; do
    if gcloud secrets versions describe latest --secret "$secret" >/dev/null 2>&1; then
        echo "$secret is stored already."
        continue
    fi
    printf 'Paste %s: ' "$secret"
    stty -echo 2>/dev/null || true
    read -r value
    stty echo 2>/dev/null || true
    echo
    if [ -z "$value" ]; then
        echo "Nothing was pasted. Run this again to continue." >&2
        exit 1
    fi
    gcloud secrets describe "$secret" >/dev/null 2>&1 || gcloud secrets create "$secret"
    printf %s "$value" | gcloud secrets versions add "$secret" --data-file -
done
unset value

# Who may read what.
allow() {
    gcloud secrets add-iam-policy-binding "$1" --role roles/secretmanager.secretAccessor \
        --member "serviceAccount:$2@$domain" >/dev/null
}
for account in aadaa-api aadaa-worker aadaa-webhooks; do
    allow plaid-client-id "$account"
    allow plaid-secret "$account"
done
for account in aadaa-worker aadaa-webhooks; do
    allow supabase-ca "$account"
done
allow worker-db-password aadaa-worker
allow webhook-db-password aadaa-webhooks

# The key that seals bank tokens. Google never hands it out, not even to the owner, and
# waits 30 days before it destroys a version. Only the API and the worker may use it.
ring="aadaa --location $region" key="bank-tokens --keyring aadaa --location $region"
# shellcheck disable=SC2086
{
    gcloud kms keyrings describe $ring >/dev/null 2>&1 || gcloud kms keyrings create $ring
    gcloud kms keys describe $key >/dev/null 2>&1 ||
        gcloud kms keys create $key --purpose encryption
    for account in aadaa-api aadaa-worker; do
        gcloud kms keys add-iam-policy-binding $key \
            --role roles/cloudkms.cryptoKeyEncrypterDecrypter \
            --member "serviceAccount:$account@$domain" >/dev/null
    done
}

# The worker adds tasks to one queue, and may only name the account that calls it back.
# A run lasts up to 10 minutes, so three attempts end within the hour that ADR 0018
# waits before it sends another task.
queue="bank-refresh --location $tasks_region" verb=update
# shellcheck disable=SC2086
{
    gcloud tasks queues describe $queue >/dev/null 2>&1 || verb=create
    gcloud tasks queues "$verb" $queue --max-attempts 3 \
        --min-backoff 60s --max-backoff 600s --max-concurrent-dispatches 2
    gcloud tasks queues add-iam-policy-binding $queue --role roles/cloudtasks.enqueuer \
        --member "serviceAccount:aadaa-worker@$domain" >/dev/null
}
gcloud iam service-accounts add-iam-policy-binding "aadaa-invoker@$domain" \
    --role roles/iam.serviceAccountUser \
    --member "serviceAccount:aadaa-worker@$domain" >/dev/null
echo "The accounts, secrets, key and queue are ready. Next: infrastructure/deploy-worker.sh"
