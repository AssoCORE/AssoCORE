#!/bin/sh
# Applies the association's retention settings to Nextcloud (#380): how long
# deleted files stay in the trash, older file versions are kept, and activity
# entries live. Admins change them in AssoCORE (PUT /settings/); Nextcloud keeps
# them in config.php, which no Nextcloud API changes, so Nextcloud pulls them.
#
# Runs at each Nextcloud start (before-starting hook) and every 5 minutes from the
# cron container or sidecar (./crontab), as www-data. Never fails: with AssoCORE
# unreachable or answering oddly, the current values stay.
set -u

occ() { php /var/www/html/occ --no-interaction "$@"; }

# Write only a changed value: rewriting config.php every 5 minutes would churn it.
apply() {
    key=$1 value=$2
    shift 2
    if [ "$(occ config:system:get "$key" 2>/dev/null)" != "$value" ]; then
        occ config:system:set "$key" --value="$value" "$@" >/dev/null &&
            echo "AssoCORE retention: $key set to $value"
    fi
}

# A fresh install keeps everything bounded until AssoCORE first answers. These
# match the settings' defaults in back/app/core/settings.py.
for key in trashbin_retention_obligation versions_retention_obligation; do
    [ -n "$(occ config:system:get "$key" 2>/dev/null)" ] || apply "$key" "auto, 30"
done
[ -n "$(occ config:system:get activity_expire_days 2>/dev/null)" ] ||
    apply activity_expire_days 30 --type=integer

if [ -z "${ASSOCORE_API_URL:-}" ]; then
    echo "AssoCORE retention: ASSOCORE_API_URL is unset, keeping the current values"
    exit 0
fi
if ! json=$(curl -fsS --max-time 10 "$ASSOCORE_API_URL/public/nextcloud/retention" 2>/dev/null); then
    echo "AssoCORE retention: $ASSOCORE_API_URL unreachable, keeping the current values"
    exit 0
fi
# Three whole numbers within the settings' bounds, or nothing is changed.
# shellcheck disable=SC2016 # PHP code: its $ are PHP's
if ! values=$(printf '%s' "$json" | php -r '
    $d = json_decode(stream_get_contents(STDIN), true);
    foreach (["trash_days", "versions_days", "activity_days"] as $k) {
        $v = $d[$k] ?? null;
        if (!is_int($v) || $v < 1 || $v > 365) { exit(1); }
        echo $v, " ";
    }'); then
    echo "AssoCORE retention: unexpected answer, keeping the current values"
    exit 0
fi
# shellcheck disable=SC2086 # three numbers, split on purpose
set -- $values

# "auto, D": gone after D days at most, earlier if the account runs out of space.
apply trashbin_retention_obligation "auto, $1"
apply versions_retention_obligation "auto, $2"
apply activity_expire_days "$3" --type=integer
exit 0
