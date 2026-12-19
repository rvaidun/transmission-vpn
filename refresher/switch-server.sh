#!/usr/bin/env bash
# Pin transmission to one Nord server: recreate the service with
# OPENVPN_CONFIG=<host>.<proto> and record <host> in the state file.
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

log "recreating service '$SERVICE' with OPENVPN_CONFIG=$host.$PROTO"
if ! ( cd "$WORKSPACE" && OPENVPN_CONFIG="$host.$PROTO" docker compose up -d --force-recreate --no-deps "$SERVICE" ); then
    log "docker compose recreate failed; state file NOT updated"
    exit 1
fi
echo "$host" > "$STATE_FILE"
log "pinned to $host"
