#!/bin/sh
# Install as root-owned /etc/letsencrypt/renewal-hooks/deploy/tesla-nginx-reload.
# Run after a successful renewal; validate configuration before reloading.
set -eu

nginx_bin=${TESLA_NGINX_BIN:-/usr/sbin/nginx}
nginx_service=${TESLA_NGINX_SERVICE:-nginx}

"$nginx_bin" -t
if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet "$nginx_service"; then
    systemctl reload "$nginx_service"
else
    "$nginx_bin" -s reload
fi
