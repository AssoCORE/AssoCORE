#!/bin/sh
# Nextcloud's own setup for AssoCORE (#247): Office (Collabora), Team folders,
# bounded retention, and nothing contacting outside services on its own.
#
# Mounted in /docker-entrypoint-hooks.d/before-starting/, so the image runs it as
# www-data at every start, right after a first install too: a fresh `up` is
# complete, and an existing install picks up changes. Every step is idempotent.
# A failing hook stops Nextcloud from starting, so only what Office needs to work
# at all exits non-zero; Collabora being down is reported and retried next start.
set -eu

occ() { php /var/www/html/occ --no-interaction "$@"; }

: "${COLLABORA_URL:?the address Nextcloud reaches Collabora at, e.g. http://collabora:9980}"
: "${NEXTCLOUD_WOPI_CALLBACK_URL:?the address Collabora reaches Nextcloud at, e.g. http://nextcloud}"
: "${COLLABORA_ALLOWLIST:?the networks Collabora calls Nextcloud from, e.g. 172.16.0.0/12}"

# --- Apps ----------------------------------------------------------------------
for app in richdocuments groupfolders; do
    if occ app:getpath "$app" >/dev/null 2>&1; then
        occ app:enable "$app" >/dev/null
    else
        occ app:install "$app"
    fi
done

# Apps that contact outside services without anyone asking: the weather (sends the
# user's location), announcements and update checks (nextcloud.com) and the usage
# survey.
for app in weather_status nextcloud_announcements survey_client updatenotification; do
    occ app:disable "$app" >/dev/null 2>&1 || true
done
occ config:system:set updatechecker --value=false --type=boolean >/dev/null
# lookup_server_connector can't be disabled: it publishes profile data to
# lookup.nextcloud.com unless lookup_server is empty. Stored as '', not removed:
# without the key it falls back to that server.
occ config:system:set lookup_server --value='' >/dev/null

# --- Office --------------------------------------------------------------------
# Nextcloud fetches Collabora's discovery at COLLABORA_URL; the browser gets the
# public address Collabora advertises in it (its server_name). Collabora calls
# Nextcloud back at the callback URL, and only from the allow-listed networks.
occ config:app:set richdocuments wopi_allowlist --value="$COLLABORA_ALLOWLIST" >/dev/null
occ config:app:set richdocuments disable_certificate_verification --value=no >/dev/null
# activate-config stores both URLs (it blanks any it isn't given), then reads the
# discovery. Without Collabora it still stores them, and fails only the read.
if ! occ richdocuments:activate-config --wopi-url="$COLLABORA_URL" \
    --callback-url="$NEXTCLOUD_WOPI_CALLBACK_URL" >/dev/null 2>&1; then
    echo "AssoCORE hook: Collabora isn't answering at $COLLABORA_URL yet;" \
        "Nextcloud reads its discovery again on the first document opened."
fi

# --- Retention (GDPR register: Nextcloud storage) ---------------------------------
# "auto, D": deleted files and old versions go after D days at most, earlier if
# the account runs out of space. Activity entries go after their own period.
occ config:system:set trashbin_retention_obligation \
    --value="auto, ${NEXTCLOUD_TRASH_RETENTION_DAYS:-30}" >/dev/null
occ config:system:set versions_retention_obligation \
    --value="auto, ${NEXTCLOUD_VERSIONS_RETENTION_DAYS:-30}" >/dev/null
occ config:system:set activity_expire_days \
    --value="${NEXTCLOUD_ACTIVITY_RETENTION_DAYS:-30}" --type=integer >/dev/null

# The expiry jobs above are background jobs. In the default "ajax" mode they run
# only while someone browses Nextcloud's web UI, which AssoCORE's members never do:
# the cron container (compose) or sidecar (k8s) runs them every 5 minutes instead.
occ background:cron >/dev/null

echo "AssoCORE hook: Office, Team folders and retention configured"
