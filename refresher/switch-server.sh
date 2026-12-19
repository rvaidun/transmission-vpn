#!/usr/bin/env bash
# Pin transmission to one Nord server: write OPENVPN_CONFIG=<host>.<proto> to
# the repo's .env (so a plain `docker compose up` on the host keeps the pin
# instead of falling back to the whole P2P group), recreate the service, and
# record <host> in the state file.
# Shared by refresh-once.sh (hourly/manual refresh) and vpn-panel (the web
# UI's server picker); a lock keeps them from switching at the same time.
#
#   switch-server.sh us12345.nordvpn.com
#
# Exit: 0 switched, 1 compose failed, 2 bad hostname, 75 another switch running.

set -uo pipefail

host="${1:?usage: switch-server.sh <hostname>}"
PROTO="${NORDVPN_PROTOCOL:-udp}"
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
set_env_pin() {
    local rest
    rest="$(grep -v '^OPENVPN_CONFIG=' "$ENV_FILE" 2>/dev/null)"
    { [[ -n "$rest" ]] && printf '%s\n' "$rest"; printf 'OPENVPN_CONFIG=%s\n' "$1"; } > "$ENV_FILE"
}
previous_pin="$(grep -m1 '^OPENVPN_CONFIG=' "$ENV_FILE" 2>/dev/null | cut -d= -f2-)"
set_env_pin "$host.$PROTO"

log "recreating service '$SERVICE' with OPENVPN_CONFIG=$host.$PROTO"
if ! ( cd "$WORKSPACE" && OPENVPN_CONFIG="$host.$PROTO" docker compose up -d --force-recreate --no-deps "$SERVICE" ); then
    log "docker compose recreate failed; state file NOT updated"
    if [[ -n "$previous_pin" ]]; then
        set_env_pin "$previous_pin"
    else
        rest="$(grep -v '^OPENVPN_CONFIG=' "$ENV_FILE")"
        printf '%s\n' "$rest" > "$ENV_FILE"
    fi
    exit 1
fi
echo "$host" > "$STATE_FILE"
log "pinned to $host"
