#!/bin/bash
# One-time setup when the codespace is created.
set -e
SITE=demo.localhost
cd /home/frappe/frappe-bench

[ -d /workspaces/jail ] || git clone https://github.com/AliShaatani/Jail-app.git /workspaces/jail
ln -sfn /workspaces/ratings apps/ratings
ln -sfn /workspaces/jail apps/jail
env/bin/pip install -q -e apps/ratings -e apps/jail
ls -1 apps > sites/apps.txt

bench set-config -g db_host mariadb
bench set-config -g redis_cache redis://redis-cache:6379
bench set-config -g redis_queue redis://redis-queue:6379
bench set-config -g redis_socketio redis://redis-queue:6379
bench build --app ratings
bench build --app jail

wait-for-it -t 120 mariadb:3306
# shortcut: site lives in the container, so "Rebuild container" wipes it; fine for a demo
[ -d sites/$SITE ] || bench new-site $SITE --admin-password admin --db-root-password 123 \
  --mariadb-user-host-login-scope='%' --install-app ratings --install-app jail
bench --site $SITE set-config developer_mode 1
bench --site $SITE scheduler enable
bench use $SITE
