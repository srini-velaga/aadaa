#!/bin/sh
# Build and deploy the bank worker and the receiver for Plaid's updates. The first time
# they start turned off. See docs/bank-updates.md.
set -eu

if [ "$#" -ne 3 ]; then
    echo "usage: $0 GOOGLE_PROJECT SUPABASE_POOLER_HOST SUPABASE_PROJECT_REF" >&2
    exit 2
fi
project=$1 host=$2 ref=$3
region=${REGION:-us-east5}
export CLOUDSDK_CORE_PROJECT="$project" CLOUDSDK_CORE_DISABLE_PROMPTS=1
domain="$project.iam.gserviceaccount.com"
tasks_region=us-east4

if [ -n "$(git status --porcelain)" ]; then
    echo "Commit or discard local changes first, so the images match their commit." >&2
    exit 1
fi
if ! gcloud kms keys describe bank-tokens --keyring aadaa --location "$region" >/dev/null; then
    echo "Run infrastructure/setup-worker.sh for $project first." >&2
    exit 1
fi

commit=$(git rev-parse --short=12 HEAD)
registry="$region-docker.pkg.dev"
images="$registry/$project/aadaa"
gcloud auth configure-docker "$registry" --quiet
# The receiver is a second program in the API's image.
for service in api worker; do
    docker build --platform linux/amd64 -f infrastructure/python.Dockerfile \
        --build-arg SERVICE=$service --build-arg PORT=8080 -t "$images/$service:$commit" .
    sh infrastructure/push-image.sh "$images/$service:$commit"
done

# Cloud Run gives every service this address, so it is known before the first deployment.
number=$(gcloud projects describe "$project" --format 'value(projectNumber)')
worker="https://aadaa-worker-$number.$region.run.app"
receiver="https://aadaa-webhooks-$number.$region.run.app"
settings="POSTGRES_HOST=$host,POSTGRES_PORT=5432,POSTGRES_DB=postgres,PGSSLMODE=verify-full,PGSSLROOTCERT=/certs/supabase.crt,PLAID_ENV=production"
secrets="/certs/supabase.crt=supabase-ca:latest,PLAID_CLIENT_ID=plaid-client-id:latest,PLAID_SECRET=plaid-secret:latest"

key="projects/$project/locations/$region/keyRings/aadaa/cryptoKeys/bank-tokens"

# Google checks both the network and the caller, because the worker itself does not.
# The timeout is RUN_LIMIT in financial_core.jobs.
gcloud run deploy aadaa-worker --region "$region" --image "$images/worker:$commit" \
    --no-allow-unauthenticated --invoker-iam-check --ingress internal \
    --service-account "aadaa-worker@$domain" \
    --min-instances 0 --max-instances 1 --concurrency 4 \
    --cpu 1 --memory 512Mi --cpu-boost --timeout 600 \
    --set-env-vars "$settings,POSTGRES_USER=finance_worker.$ref,TASKS_QUEUE=projects/$project/locations/$tasks_region/queues/bank-refresh,TASKS_WORKER_URL=$worker,TASKS_INVOKER=aadaa-invoker@$domain,BANK_TOKEN_KMS_KEY=$key" \
    --set-secrets "$secrets,WORKER_DB_PASSWORD=worker-db-password:latest"
gcloud run services add-iam-policy-binding aadaa-worker --region "$region" \
    --role roles/run.invoker --member "serviceAccount:aadaa-invoker@$domain" >/dev/null

# Anyone can reach the receiver. It has its own login, which can only add jobs. The
# password is there twice, because /ready reads the general name.
gcloud run deploy aadaa-webhooks --region "$region" --image "$images/api:$commit" \
    --command /app/.venv/bin/uvicorn \
    --args=finance_api.receiver:app,--host,0.0.0.0,--port,8080 \
    --allow-unauthenticated --service-account "aadaa-webhooks@$domain" \
    --min-instances 0 --max-instances 1 --concurrency 10 \
    --cpu 1 --memory 512Mi --cpu-boost --timeout 30 \
    --set-env-vars "$settings,POSTGRES_USER=finance_webhooks.$ref" \
    --set-secrets "$secrets,WEBHOOK_DB_PASSWORD=webhook-db-password:latest,POSTGRES_PASSWORD=webhook-db-password:latest"

schedule="bank-sweep --location $tasks_region"
# shellcheck disable=SC2086
if ! gcloud scheduler jobs describe $schedule >/dev/null 2>&1; then
    gcloud scheduler jobs create http $schedule --schedule '*/5 * * * *' \
        --uri "$worker/tasks/sweep" --http-method post --attempt-deadline 240s \
        --oidc-service-account-email "aadaa-invoker@$domain" \
        --oidc-token-audience "$worker"
    if ! gcloud scheduler jobs pause $schedule; then
        echo "The schedule is ON. Run: sh infrastructure/bank-updates.sh off $project" >&2
        exit 1
    fi
fi
# After a rollback, visitors would still get the older version.
for service in worker webhooks; do
    gcloud run services update-traffic "aadaa-$service" --region "$region" --to-latest
done

failed=
expect() {
    if [ "$2" != "$3" ]; then
        echo "$1: expected $2, got $3." >&2
        failed=yes
    fi
}
status() { curl -sS -o /dev/null -w '%{http_code}' --max-time 60 "$@"; }
for service in worker webhooks; do
    gcloud run services describe "aadaa-$service" --region "$region" --format json |
        grep -qF "https://aadaa-$service-$number.$region.run.app" ||
        expect "The address of aadaa-$service" "the one with $number" another
done
expect "The receiver's database login" 200 "$(status "$receiver/ready")"
expect "An unsigned update" 401 "$(status -d '{}' "$receiver/webhooks/plaid")"
# Its key does not exist, so the receiver has to ask Plaid. 503 means that Plaid could
# not be asked, for example because of wrong keys.
forged=$(python3 -c '
import base64, json, uuid
part = lambda data: base64.urlsafe_b64encode(data).decode().rstrip("=")
header = {"alg": "ES256", "typ": "JWT", "kid": str(uuid.uuid4())}
print(part(json.dumps(header).encode()), part(b"{}"), part(bytes(64)), sep=".")')
expect "A forged update" 401 \
    "$(status -d '{}' -H "Plaid-Verification: $forged" "$receiver/webhooks/plaid")"
# Google answers 404 or 403 before the worker sees a call. Your own account may call it,
# but not from the internet.
identity=$(gcloud auth print-identity-token)
for call in "" "$identity"; do
    answer=$(status -X POST -d '' -H "Authorization: Bearer $call" "$worker/tasks/sweep")
    case $answer in
        403 | 404) ;;
        *) expect "The worker, called from outside" "403 or 404" "$answer" ;;
    esac
done
[ -z "$failed" ] || exit 1

echo "Deployed $commit."
# shellcheck disable=SC2086
echo "Bank updates are $(gcloud scheduler jobs describe $schedule --format 'value(state)')."
echo "Turn them on or off with: sh infrastructure/bank-updates.sh on|off $project"
