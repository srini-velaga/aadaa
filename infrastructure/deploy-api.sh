#!/bin/sh
# Build the API and deploy it to Cloud Run. See docs/deployment.md.
# Each environment is its own Google Cloud project, so the same steps serve them all.
set -eu

if [ "$#" -ne 3 ]; then
    echo "usage: $0 GOOGLE_PROJECT SUPABASE_POOLER_HOST SUPABASE_PROJECT_REF" >&2
    exit 2
fi
project=$1 host=$2 ref=$3
region=${REGION:-us-east1}
if [ -n "$(git status --porcelain)" ]; then
    echo "Commit or discard local changes first, so the image matches its commit." >&2
    exit 1
fi
registry="$region-docker.pkg.dev"
image="$registry/$project/aadaa/api:$(git rev-parse --short=12 HEAD)"

gcloud auth configure-docker "$registry" --quiet
docker build --platform linux/amd64 -f infrastructure/python.Dockerfile \
    --build-arg SERVICE=api --build-arg PORT=8080 -t "$image" .
docker push "$image"

# Only the read-only demo login is passed. Without PRIVATE_DB_PASSWORD and the
# SUPABASE_ settings, every private endpoint refuses with 401 or 503.
# One instance with 10 requests at a time stays under Supabase's 15 connections
# and caps the bill.
gcloud run deploy aadaa-api --project "$project" --region "$region" \
    --image "$image" --allow-unauthenticated \
    --service-account "aadaa-api@$project.iam.gserviceaccount.com" \
    --min-instances 0 --max-instances 1 --concurrency 10 \
    --cpu 1 --memory 512Mi --cpu-boost --timeout 30 \
    --set-env-vars "POSTGRES_HOST=$host,POSTGRES_PORT=5432,POSTGRES_DB=postgres,POSTGRES_USER=finance_demo_reader.$ref,PGSSLMODE=verify-full,PGSSLROOTCERT=/certs/supabase.crt" \
    --update-secrets "DEMO_DB_PASSWORD=demo-db-password:latest,/certs/supabase.crt=supabase-ca:latest"

url=$(gcloud run services describe aadaa-api --project "$project" --region "$region" \
    --format 'value(status.url)')
curl -fsS --retry 3 --max-time 30 "$url/health"
curl -fsS --retry 3 --max-time 30 "$url/v1/demo/checking"
echo
echo "Deployed $image"
echo "API_BASE_URL for Vercel: $url"
