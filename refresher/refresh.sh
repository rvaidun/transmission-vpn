#!/usr/bin/env bash
# Long-running loop entrypoint: every $REFRESH_INTERVAL_SECS, run refresh-once.
# All the actual logic lives in refresh-once.sh so a manual `docker exec`
# can reuse it.

set -uo pipefail

INTERVAL_SECS="${REFRESH_INTERVAL_SECS:-3600}"
LOAD_THRESHOLD_PP="${LOAD_THRESHOLD_PP:-20}"
PROTO="${NORDVPN_PROTOCOL:-udp}"
GROUP_IDENTIFIER="${NORD_GROUP_IDENTIFIER:-legacy_p2p}"

log() { printf '[%s] %s\n' "$(date -Iseconds)" "$*"; }

log "nordvpn-refresher starting (interval=${INTERVAL_SECS}s, threshold=${LOAD_THRESHOLD_PP}pp, proto=$PROTO, group=$GROUP_IDENTIFIER)"
log "sleeping ${INTERVAL_SECS}s before first check"

while true; do
    sleep "$INTERVAL_SECS"
    /usr/local/bin/refresh-once.sh || log "refresh-once exited with $?"
done
