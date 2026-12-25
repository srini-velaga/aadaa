# Shared by the scripts that set up an email alert. Needs gc() from the caller. All alerts
# use one email address.

# Creates the email channel, or changes its address, and prints its name. Store the name
# in a variable of its own, or set -e does not see a failure.
email_channel() {
    # Before there were other alerts, it was named after the backup.
    channel=$(gc beta monitoring channels list \
        --filter 'displayName="aadaa alerts" OR displayName="aadaa backup"' \
        --format 'value(name)')
    if [ -n "$channel" ]; then
        gc beta monitoring channels update "$channel" --display-name "aadaa alerts" \
            --update-channel-labels "email_address=$1" >&2
    else
        channel=$(gc beta monitoring channels create --display-name "aadaa alerts" \
            --type email --channel-labels "email_address=$1" --format 'value(name)')
    fi
    echo "$channel"
}

# Creates or updates the alert in a file, which emails the given channel.
set_alert() {
    name=$(sed -n 's/^  "displayName": "\(.*\)",$/\1/p' "$2")
    policy=$(gc monitoring policies list --filter "displayName=\"$name\"" \
        --format 'value(name)')
    alert=$(sed "s|CHANNEL|$1|" "$2")
    if [ -n "$policy" ]; then
        gc monitoring policies update "$policy" --policy "$alert"
    else
        gc monitoring policies create --policy "$alert"
    fi
}
