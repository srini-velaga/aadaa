#!/bin/sh
# Set up the nightly backup of the private database, or update it. Safe to repeat. It
# does not make a backup by itself. See docs/backups.md.
set -eu

if [ "$#" -ne 5 ]; then
    echo "usage: $0 GOOGLE_PROJECT SUPABASE_POOLER_HOST SUPABASE_PROJECT_REF PUBLIC_KEY EMAIL" >&2
    exit 2
fi
project=$1 host=$2 ref=$3 key=$4 email=$5
region=${REGION:-us-east5}
# Google stores 5 GB for free in this region. Its scheduler does not run in us-east5.
bucket="gs://$project-backups" bucket_region=us-east1 timer_region=us-east4
job="aadaa-backup@$project.iam.gserviceaccount.com"
timer="aadaa-backup-timer@$project.iam.gserviceaccount.com"

case $key in
    age1*) ;;
    *) echo "The fourth value must be the public key, age1..." >&2; exit 1 ;;
esac
if [ -n "$(git status --porcelain)" ]; then
    echo "Commit or discard local changes first, so the image matches its commit." >&2
    exit 1
fi

gc() { gcloud "$@" --project "$project"; }
exists() { gc "$@" >/dev/null 2>&1; }

if exists secrets describe demo-db-password; then
    echo "$project holds demo-db-password, so it is the demo." >&2
    exit 1
fi
if ! exists secrets describe backup-db-password; then
    echo "Create the secret backup-db-password first." >&2
    exit 1
fi

gc services enable run.googleapis.com cloudscheduler.googleapis.com \
    monitoring.googleapis.com storage.googleapis.com
for account in "$job" "$timer"; do
    exists iam service-accounts describe "$account" ||
        gc iam service-accounts create "${account%%@*}"
done

# No earlier version and no deleted copy is kept, so a copy is gone within seven days.
exists storage buckets describe "$bucket" ||
    gc storage buckets create "$bucket" --location "$bucket_region" \
        --uniform-bucket-level-access --public-access-prevention \
        --soft-delete-duration 0
gc storage buckets update "$bucket" --clear-soft-delete --no-versioning \
    --lifecycle-file infrastructure/backup-expiry.json
# The job can add a copy. It cannot read, replace or delete one.
gc storage buckets add-iam-policy-binding "$bucket" \
    --member "serviceAccount:$job" --role roles/storage.objectCreator
for secret in supabase-ca backup-db-password; do
    gc secrets add-iam-policy-binding "$secret" \
        --member "serviceAccount:$job" --role roles/secretmanager.secretAccessor
done

registry="$region-docker.pkg.dev"
image="$registry/$project/aadaa/backup:$(git rev-parse --short=12 HEAD)"
gcloud auth configure-docker "$registry" --quiet
docker build --platform linux/amd64 -f infrastructure/backup.Dockerfile -t "$image" .
docker push "$image"
gc run jobs deploy aadaa-backup --region "$region" --image "$image" \
    --service-account "$job" --tasks 1 --max-retries 2 --task-timeout 10m \
    --cpu 1 --memory 512Mi \
    --set-env-vars "POSTGRES_HOST=$host,POSTGRES_PORT=5432,POSTGRES_DB=postgres,POSTGRES_USER=finance_backup.$ref,PGSSLMODE=verify-full,PGSSLROOTCERT=/certs/supabase.crt,BACKUP_BUCKET=$project-backups,BACKUP_PUBLIC_KEY=$key" \
    --set-secrets "BACKUP_DB_PASSWORD=backup-db-password:latest,/certs/supabase.crt=supabase-ca:latest"

channel=$(gc beta monitoring channels list --filter 'displayName="aadaa backup"' \
    --format 'value(name)')
if [ -n "$channel" ]; then
    gc beta monitoring channels update "$channel" \
        --update-channel-labels "email_address=$email"
else
    channel=$(gc beta monitoring channels create --display-name "aadaa backup" \
        --type email --channel-labels "email_address=$email" --format 'value(name)')
fi
policy=$(gc monitoring policies list --filter 'displayName="aadaa backup is missing"' \
    --format 'value(name)')
alert=$(sed "s|CHANNEL|$channel|" infrastructure/backup-alert.json)
if [ -n "$policy" ]; then
    gc monitoring policies update "$policy" --policy "$alert"
else
    gc monitoring policies create --policy "$alert"
fi

# The timer can start the job and nothing else.
gc run jobs add-iam-policy-binding aadaa-backup --region "$region" \
    --member "serviceAccount:$timer" --role roles/run.invoker
exists scheduler jobs describe aadaa-backup-nightly --location "$timer_region" ||
    gc scheduler jobs create http aadaa-backup-nightly --location "$timer_region" \
        --schedule "10 7 * * *" --time-zone Etc/UTC --max-retry-attempts 3 \
        --http-method POST --oauth-service-account-email "$timer" \
        --uri "https://run.googleapis.com/v2/projects/$project/locations/$region/jobs/aadaa-backup:run"

echo
echo "Ready. The timer makes a copy at 07:10 UTC, unless you paused it. During a restore,"
echo "do not make one before the guide says so. To make one now, run:"
echo "gcloud run jobs execute aadaa-backup --region $region --project $project --wait"
