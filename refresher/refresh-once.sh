#!/usr/bin/env bash
# One iteration of the Nord-server refresh logic:
#   - Query Nord's recommendation API for the top P2P server.
#   - If we have no prior state, pin to it.
#   - If we're already on it, no-op.
#   - Otherwise compare current vs. recommended load; switch only if the
#     improvement is at least LOAD_THRESHOLD_PP percentage points.
#     LOAD_THRESHOLD_PP=0 means "switch on any difference" — that's what the
#     manual refresh uses.

set -uo pipefail

LOAD_THRESHOLD_PP="${LOAD_THRESHOLD_PP:-20}"
PROTO="${NORDVPN_PROTOCOL:-udp}"
GROUP_IDENTIFIER="${NORD_GROUP_IDENTIFIER:-legacy_p2p}"
SERVICE="${TRANSMISSION_SERVICE:-transmission}"
WORKSPACE="${WORKSPACE_DIR:-/workspace}"
STATE_DIR="${STATE_DIR:-/state}"
STATE_FILE="$STATE_DIR/current-server"
NORD_API="https://api.nordvpn.com/v1/servers"

log() { printf '[%s] %s\n' "$(date -Iseconds)" "$*"; }

fetch_best() {
    curl -fsS --max-time 15 \
        "$NORD_API/recommendations?filters%5Bservers_groups%5D%5Bidentifier%5D=${GROUP_IDENTIFIER}&limit=1" \
        2>/dev/null \
        | jq -r 'if length > 0 and .[0].hostname and .[0].load != null then "\(.[0].hostname) \(.[0].load)" else empty end'
}

fetch_load_for() {
    local host=$1
    curl -fsS --max-time 15 \
        "$NORD_API?filters%5Bhostname%5D=${host}&limit=1" \
        2>/dev/null \
        | jq -r 'if length > 0 and .[0].load != null then .[0].load else empty end'
}

recreate_transmission() {
    local config=$1
    log "recreating service '$SERVICE' with OPENVPN_CONFIG=$config"
    if ! ( cd "$WORKSPACE" && OPENVPN_CONFIG="$config" docker compose up -d --force-recreate "$SERVICE" ); then
        log "docker compose recreate failed; state file NOT updated"
        return 1
    fi
}

mkdir -p "$STATE_DIR"

pair="$(fetch_best)"
if [[ -z "$pair" ]]; then
    log "no valid recommendation from Nord API"
    exit 1
fi
best_host="${pair% *}"
best_load="${pair#* }"
log "Nord recommends $best_host (load ${best_load}%)"

if [[ -f "$STATE_FILE" ]]; then
    current_host="$(cat "$STATE_FILE")"
else
    current_host=""
fi

if [[ -z "$current_host" ]]; then
    log "no prior state — pinning to $best_host"
    if recreate_transmission "${best_host}.${PROTO}"; then
        echo "$best_host" > "$STATE_FILE"
    fi
    exit 0
fi

if [[ "$best_host" == "$current_host" ]]; then
    log "already on best ($current_host)"
    exit 0
fi

current_load="$(fetch_load_for "$current_host")"
if [[ -z "$current_load" ]]; then
    log "couldn't fetch load for current server $current_host; staying put"
    exit 0
fi

delta=$(( current_load - best_load ))
log "current=$current_host (load ${current_load}%) → best=$best_host (load ${best_load}%); delta=${delta}pp, threshold=${LOAD_THRESHOLD_PP}pp"

if (( delta >= LOAD_THRESHOLD_PP )); then
    if recreate_transmission "${best_host}.${PROTO}"; then
        echo "$best_host" > "$STATE_FILE"
    fi
else
    log "delta below threshold; staying on $current_host"
fi
