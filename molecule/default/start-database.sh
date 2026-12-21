#!/usr/bin/env bash
set -euo pipefail
init=$(command -v mariadb-install-db || command -v mysql_install_db)
"$init" --user=mysql
server=/usr/libexec/mariadbd
if [[ ! -x $server ]]; then server=/usr/libexec/mysqld; fi

# Simulate an existing installation that used DNS grants. Use a different
# socket so the prepare play can only see the final server.
socket=/var/lib/mysql/bootstrap.sock
"$server" --user=mysql --skip-networking --socket="$socket" &
bootstrap=$!
for attempt in {1..60}; do
    if mysqladmin --socket="$socket" ping >/dev/null 2>&1; then break; fi
    sleep 1
done
mysql --socket="$socket" -e "CREATE USER 'gfac'@'retired.example.invalid' IDENTIFIED BY 'fixture';"
mysqladmin --socket="$socket" shutdown
wait "$bootstrap"
exec "$server" --user=mysql --skip-networking --skip-name-resolve
