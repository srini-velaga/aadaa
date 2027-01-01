#!/bin/sh
# Let the demo's workflow on GitHub publish the API, once for the demo. No key is made.
# Safe to repeat. See docs/deployment.md.
set -eu

if [ "$#" -ne 1 ]; then
    echo "usage: $0 GOOGLE_PROJECT" >&2
    exit 2
fi
region=${REGION:-us-east5}
export CLOUDSDK_CORE_PROJECT="$1" CLOUDSDK_CORE_DISABLE_PROMPTS=1
domain="$1.iam.gserviceaccount.com"
deployer="github-deploy@$domain"

# These numbers never change or get reused, unlike the names of an account and a repository.
repository=1509653078 owner=108430670
workflow=srini-velaga/aadaa/.github/workflows/deploy-demo.yml@refs/heads/main

if ! gcloud secrets describe demo-db-password >/dev/null; then
    echo "$1 is not the demo. Nothing was changed." >&2
    exit 1
fi
if gcloud secrets describe private-db-password >/dev/null 2>&1; then
    echo "$1 holds the private environment. Nothing was changed." >&2
    exit 1
fi

if ! command -v psql >/dev/null; then
    echo "psql is missing. Run this in Cloud Shell. Nothing was changed." >&2
    exit 1
fi

gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com

# Google can need a minute before it knows something that was just created.
again() {
    tries=1
    until "$@" >/dev/null; do
        if [ "$tries" -eq 6 ]; then return 1; fi
        tries=$((tries + 1))
        echo "Google is not ready. Trying again." >&2
        sleep 15
    done
}

gcloud iam service-accounts describe "$deployer" >/dev/null 2>&1 ||
    gcloud iam service-accounts create github-deploy

# Only this workflow file, as it is on main, gets in. A pull request never does.
pool="github --location global"
# shellcheck disable=SC2086
gcloud iam workload-identity-pools describe $pool >/dev/null 2>&1 ||
    gcloud iam workload-identity-pools create $pool
provider="deploy-demo --location global --workload-identity-pool github"
action=update-oidc
# shellcheck disable=SC2086
gcloud iam workload-identity-pools providers describe $provider >/dev/null 2>&1 ||
    action=create-oidc
condition="assertion.repository_id == '$repository'"
condition="$condition && assertion.repository_owner_id == '$owner'"
condition="$condition && assertion.ref == 'refs/heads/main'"
condition="$condition && assertion.workflow_ref == '$workflow'"
condition="$condition && assertion.event_name in ['workflow_run', 'workflow_dispatch']"
# shellcheck disable=SC2086
again gcloud iam workload-identity-pools providers $action $provider \
    --issuer-uri https://token.actions.githubusercontent.com \
    --attribute-mapping "google.subject=assertion.sub,attribute.repository_id=assertion.repository_id" \
    --attribute-condition "$condition"
number=$(gcloud projects describe "$1" --format 'value(projectNumber)')
pools="projects/$number/locations/global/workloadIdentityPools"
again gcloud iam service-accounts add-iam-policy-binding "$deployer" \
    --role roles/iam.workloadIdentityUser \
    --member "principalSet://iam.googleapis.com/$pools/github/attribute.repository_id/$repository"

# The administrator password of the demo's database, for new tables. Try it before it is
# stored. It is not shown, and only standard input or the environment receives it.
work=$(mktemp -d)
trap 'stty echo 2>/dev/null || true; rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
if gcloud secrets versions describe latest --secret demo-admin-password >/dev/null 2>&1; then
    echo "demo-admin-password is stored already."
else
    gcloud secrets versions access latest --secret supabase-ca >"$work/ca.crt"
    # The API's own settings name the server and the project.
    database=$(gcloud run services describe aadaa-api --region "$region" --format json |
        python3 -c '
import json, sys
service = json.load(sys.stdin)
env = service["spec"]["template"]["spec"]["containers"][0]["env"]
values = {item["name"]: item.get("value", "") for item in env}
print(values["POSTGRES_HOST"], "postgres." + values["POSTGRES_USER"].partition(".")[2])')
    while true; do
        printf 'Paste the database password of the demo, then press Enter: '
        stty -echo 2>/dev/null || true
        read -r value || { echo "Nothing was pasted." >&2; exit 1; }
        stty echo 2>/dev/null || true
        echo
        if [ -z "$value" ]; then continue; fi
        if PGPASSWORD=$value PGSSLMODE=verify-full PGSSLROOTCERT=$work/ca.crt \
            PGCONNECT_TIMEOUT=15 psql -h "${database% *}" -p 5432 -U "${database#* }" \
            -d postgres -Atc "SELECT 'The password works.'"; then
            break
        fi
        echo "The database did not accept it. Try again, or press Ctrl+C to stop." >&2
    done
    gcloud secrets describe demo-admin-password >/dev/null 2>&1 ||
        gcloud secrets create demo-admin-password
    printf %s "$value" | gcloud secrets versions add demo-admin-password --data-file -
    unset value
fi

# It may upload images, publish this one service, and read what a migration needs.
# It cannot open the service to the public, or change who has access to anything.
member="serviceAccount:$deployer"
for secret in demo-admin-password supabase-ca; do
    again gcloud secrets add-iam-policy-binding "$secret" --member "$member" \
        --role roles/secretmanager.secretAccessor
done
again gcloud artifacts repositories add-iam-policy-binding aadaa --location "$region" \
    --member "$member" --role roles/artifactregistry.writer
again gcloud run services add-iam-policy-binding aadaa-api --region "$region" \
    --member "$member" --role roles/run.developer
again gcloud iam service-accounts add-iam-policy-binding "aadaa-api@$domain" \
    --member "$member" --role roles/iam.serviceAccountUser

# More versions mean more images. Keep the newest six, as in the private environment, and
# the ones that scripts/deploy_demo.py marks.
gcloud artifacts repositories set-cleanup-policies aadaa --location "$region" \
    --policy "$(dirname "$0")/image-cleanup.json" --no-dry-run >/dev/null

echo
echo "GITHUB READY: $pools/github/providers/deploy-demo"
