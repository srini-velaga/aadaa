#!/bin/sh
# Set up the emails about failed bank updates and errors, or update them. Safe to
# repeat. See docs/alerts.md.
set -eu

if [ "$#" -ne 2 ]; then
    echo "usage: $0 GOOGLE_PROJECT EMAIL" >&2
    exit 2
fi
project=$1 email=$2
here=$(dirname "$0")

gc() { gcloud "$@" --project "$project"; }

if gc secrets describe demo-db-password >/dev/null 2>&1; then
    echo "$project holds demo-db-password, so it is the demo." >&2
    exit 1
fi

. "$here/alert.sh"
gc services enable monitoring.googleapis.com logging.googleapis.com
channel=$(email_channel "$email")
for alert in worker-silent worker-errors api-errors browser-errors; do
    set_alert "$channel" "$here/$alert-alert.json"
done
echo "Ready. Now test the emails, see docs/alerts.md."
