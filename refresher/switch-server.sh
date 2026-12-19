#!/usr/bin/env bash
# Pin transmission to one Nord server: write NORDVPN_SERVER=<host> to the
# repo's .env (so a plain `docker compose up` on the host keeps the pin
# instead of going back to Nord's top P2P pick), recreate the service, and
# record <host> in the state file. (The image's NordVPN script reads
# NORDVPN_SERVER and NORDVPN_PROTOCOL; it ignores OPENVPN_CONFIG.)
# Shared by refresh-once.sh (hourly/manual refresh) and vpn-panel (the web
# UI's server picker); a lock keeps them from switching at the same time.
#
#   switch-server.sh us12345.nordvpn.com
#
# Exit: 0 switched, 1 compose failed, 2 bad hostname, 75 another switch running.

set -uo pipefail

host="${1:?usage: switch-server.sh <hostname>}"
SERVICE="${TRANSMISSION_SERVICE:-transmission}"
WORKSPACE="${WORKSPACE_DIR:-/workspace}"
STATE_DIR="${STATE_DIR:-/state}"
STATE_FILE="$STATE_DIR/current-server"

log() { printf '[%s] %s\n' "$(date -Iseconds)" "$*"; }

if [[ ! "$host" =~ ^[a-z]{2}[0-9]+\.nordvpn\.com$ ]]; then
    log "not a Nord server hostname: $host"
    exit 2
fi

mkdir -p "$STATE_DIR"
exec 9>"$STATE_DIR/.switch.lock"
if ! flock -n 9; then
    log "another server switch is in progress"
    exit 75
fi

# Rewrite .env in place (not sed -i, which would replace the file with a
# root-owned copy the host user may not be able to read).
ENV_FILE="$WORKSPACE/.env"
# .env minus any pin (OPENVPN_CONFIG is the old, ignored one), plus $1 if given.
set_env_pin() {
    local rest
    rest="$(grep -vE '^(NORDVPN_SERVER|OPENVPN_CONFIG)=' "$ENV_FILE" 2>/dev/null)"
    {
        [[ -n "$rest" ]] && printf '%s\n' "$rest"
        [[ -n "${1:-}" ]] && printf 'NORDVPN_SERVER=%s\n' "$1"
    } > "$ENV_FILE"
}
previous_pin="$(grep -m1 '^NORDVPN_SERVER=' "$ENV_FILE" 2>/dev/null | cut -d= -f2-)"
set_env_pin "$host"

log "recreating service '$SERVICE' with NORDVPN_SERVER=$host"
if ! ( cd "$WORKSPACE" && NORDVPN_SERVER="$host" docker compose up -d --force-recreate --no-deps "$SERVICE" ); then
    log "docker compose recreate failed; state file NOT updated"
    set_env_pin "$previous_pin"
    exit 1
fi
echo "$host" > "$STATE_FILE"
log "pinned to $host"
