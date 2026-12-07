#!/bin/sh
# Creates the application's database and Nextcloud's, each with a user that can
# reach only its own (#373): a flaw in a Nextcloud app can't read members' data,
# and the backend never holds MariaDB's root password.
#
# MariaDB runs this once, on an empty data directory (/docker-entrypoint-initdb.d),
# after setting the root password. Shared by compose (mounted) and k8s
# (deploy-apps.sh and deploy-all.sh build the mariadb-initdb ConfigMap from this folder).
set -eu

# Names go into SQL unquoted by the shell: letters, digits and underscores only.
check_name() {
  case "$2" in
    "" | *[!A-Za-z0-9_]*)
      echo "initdb: $1 must be letters, digits and underscores" >&2
      exit 1
      ;;
  esac
}
check_name APP_DB_NAME "${APP_DB_NAME:-}"
check_name APP_DB_USER "${APP_DB_USER:-}"
check_name NEXTCLOUD_DB_NAME "${NEXTCLOUD_DB_NAME:-}"
check_name NEXTCLOUD_DB_USER "${NEXTCLOUD_DB_USER:-}"
: "${APP_DB_PASSWORD:?initdb: APP_DB_PASSWORD is empty}"
: "${NEXTCLOUD_DB_PASSWORD:?initdb: NEXTCLOUD_DB_PASSWORD is empty}"
if [ "$APP_DB_NAME" = "$NEXTCLOUD_DB_NAME" ] || [ "$APP_DB_USER" = "$NEXTCLOUD_DB_USER" ]; then
  echo "initdb: the application and Nextcloud need different databases and users" >&2
  exit 1
fi

# A password as an SQL string literal: backslashes and quotes doubled.
literal() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e "s/'/''/g"; }

database() { # name user password
  cat <<SQL
CREATE DATABASE IF NOT EXISTS \`$1\` CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
CREATE USER IF NOT EXISTS '$2'@'%' IDENTIFIED BY '$(literal "$3")';
GRANT ALL PRIVILEGES ON \`$1\`.* TO '$2'@'%';
SQL
}

{
  database "$APP_DB_NAME" "$APP_DB_USER" "$APP_DB_PASSWORD"
  database "$NEXTCLOUD_DB_NAME" "$NEXTCLOUD_DB_USER" "$NEXTCLOUD_DB_PASSWORD"
} | mariadb --protocol=socket -uroot -p"$MARIADB_ROOT_PASSWORD"

echo "initdb: created $APP_DB_NAME and $NEXTCLOUD_DB_NAME, one user each"
