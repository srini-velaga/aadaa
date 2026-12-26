#!/bin/sh
# Build the API and deploy it to Cloud Run. See docs/deployment.md.
# Each environment is its own Google Cloud project. Without a publishable key this
# deploys the demo. With one it deploys the private environment.
set -eu

if [ "$#" -ne 3 ] && [ "$#" -ne 4 ]; then
    echo "usage: $0 GOOGLE_PROJECT SUPABASE_POOLER_HOST SUPABASE_PROJECT_REF [SUPABASE_PUBLISHABLE_KEY]" >&2
    exit 2
fi
project=$1 host=$2 ref=$3 key=${4:-}
region=${REGION:-us-east5}
case $key in
    "" | sb_publishable_*) ;;
    *) echo "The fourth value must be the publishable key, sb_publishable_..." >&2; exit 1 ;;
esac
if [ -n "$(git status --porcelain)" ]; then
    echo "Commit or discard local changes first, so the image matches its commit." >&2
    exit 1
fi

# Each environment receives one login. Without PRIVATE_DB_PASSWORD and the SUPABASE_
# settings, every private endpoint refuses. Without DEMO_DB_PASSWORD, every demo one does.
if [ -z "$key" ]; then
    login=finance_demo_reader other=private-db-password
    password=DEMO_DB_PASSWORD=demo-db-password:latest
    sign_in= settings=--set-env-vars
else
    login=finance_private other=demo-db-password
    password=PRIVATE_DB_PASSWORD=private-db-password:latest
    # Keep the settings of bank-updates.sh, so that a new version turns nothing on or off.
    settings=--update-env-vars
    issuer="https://$ref.supabase.co/auth/v1"
    # The API trusts one public key, pinned until the next deployment.
    jwk=$(curl -fsS --max-time 30 "$issuer/.well-known/jwks.json" | python3 -c '
import json, os, sys
keys = [k for k in json.load(sys.stdin)["keys"] if k.get("alg") == "ES256"]
wanted = os.getenv("SUPABASE_KEY_ID")
if wanted:
    keys = [k for k in keys if k["kid"] == wanted]
if len(keys) != 1:
    sys.exit(f"Expected one ES256 signing key, found {len(keys)}. "
             "Set SUPABASE_KEY_ID to the ID of the current key.")
print(json.dumps({f: keys[0][f] for f in ("kty", "crv", "x", "y", "kid", "alg")}))')
    sign_in="|SUPABASE_ISSUER=$issuer|SUPABASE_PUBLISHABLE_KEY=$key|SUPABASE_PUBLIC_JWK=$jwk"
fi
if gcloud secrets describe "$other" --project "$project" >/dev/null 2>&1; then
    echo "$project holds $other, so it is the other environment." >&2
    exit 1
fi

registry="$region-docker.pkg.dev"
image="$registry/$project/aadaa/api:$(git rev-parse --short=12 HEAD)"

gcloud auth configure-docker "$registry" --quiet
docker build --platform linux/amd64 -f infrastructure/python.Dockerfile \
    --build-arg SERVICE=api --build-arg PORT=8080 -t "$image" .
sh infrastructure/push-image.sh "$image"

# One instance with 10 requests at a time stays under Supabase's 15 connections
# and caps the bill. The settings are separated by "|", because the key has commas.
gcloud run deploy aadaa-api --project "$project" --region "$region" \
    --image "$image" --allow-unauthenticated \
    --service-account "aadaa-api@$project.iam.gserviceaccount.com" \
    --min-instances 0 --max-instances 1 --concurrency 10 \
    --cpu 1 --memory 512Mi --cpu-boost --timeout 30 \
    "$settings" "^|^POSTGRES_HOST=$host|POSTGRES_PORT=5432|POSTGRES_DB=postgres|POSTGRES_USER=$login.$ref|PGSSLMODE=verify-full|PGSSLROOTCERT=/certs/supabase.crt$sign_in" \
    --update-secrets "$password,/certs/supabase.crt=supabase-ca:latest"

url=$(gcloud run services describe aadaa-api --project "$project" --region "$region" \
    --format 'value(status.url)')
curl -fsS --retry 3 --max-time 30 "$url/health"
if [ -z "$key" ]; then
    curl -fsS --retry 3 --max-time 30 "$url/v1/demo/checking"
else
    # An invalid token gets 503 instead of 401 when the sign-in settings are wrong.
    signed_out=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 \
        -H "Authorization: Bearer invalid" "$url/v1/accounts")
    demo=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 "$url/v1/demo/checking")
    if [ "$signed_out $demo" != "401 503" ]; then
        echo "Expected 401 without a session and 503 for the demo, got $signed_out and $demo." >&2
        exit 1
    fi
fi
echo
echo "Deployed $image"
echo "API_BASE_URL for Vercel: $url"
