# transmission-vpn

Transmission torrent client running inside Docker, with all traffic forced through NordVPN. If the VPN drops, transmission loses network — no IP leaks. A sidecar polls Nord's recommendation API hourly and switches the container to a less-loaded P2P server when the improvement is meaningful.

Based on [haugene/docker-transmission-openvpn](https://haugene.github.io/docker-transmission-openvpn/).

## Setup

1. Copy the env template and fill in real values:

   ```bash
   cp .env.example .env
   $EDITOR .env
   ```

   - `OPENVPN_USERNAME` / `OPENVPN_PASSWORD`: NordVPN **service credentials** (not your account email/password). Generate at https://my.nordaccount.com/dashboard/nordvpn/manual-setup/
   - `TRANSMISSION_RPC_USERNAME` / `TRANSMISSION_RPC_PASSWORD`: web UI / RPC auth.

   - `HOST_REPO_DIR`: absolute path of this repo on the host.
   - `DATA_DIR` (optional): where downloads go; defaults to `$HOST_REPO_DIR/data`.

2. Update `LOCAL_NETWORK` in `docker-compose.yml` to match your LAN CIDR (run `ifconfig | grep 'inet '` to find it).

3. Build and start both services (transmission + the Nord refresher sidecar):

   ```bash
   docker compose up -d --build
   docker logs -f transmission       # wait for "Initialization Sequence Completed"
   ```

4. Put the CLI wrappers on your PATH (run from the repo root):

   ```bash
   echo "export PATH=\"$(pwd)/bin:\$PATH\"" >> ~/.zshrc
   exec zsh
   ```

## On the home-server Pi

Runs on the Pi (`rahul@192.168.1.8`) from `/home/rahul/transmission`. Its
`.env` adds:

```bash
HOST_REPO_DIR=/home/rahul/transmission
DATA_DIR=/mnt/t7/torrents          # watch/ lives here
COMPOSE_FILE=docker-compose.yml:docker-compose.pi.yml
```

[`docker-compose.pi.yml`](./docker-compose.pi.yml) mounts the Jellyfin
library on the T7 and downloads straight into it: `/media/movies` by
default, `/media/series` if you pick it as the destination when adding a
torrent. Unfinished files are `<name>.part`, which Jellyfin ignores.
`transmission-ship` is only for a copy running on the Mac.

Web UI with the VPN panel: https://transmission.internal.vaidun.com (the
mini PC's Caddy → `192.168.1.8:9092`, on the tailnet and the LAN), or
http://192.168.1.8:9092 from the LAN.

## Usage

- **Web UI**: http://127.0.0.1:9092 (with the [VPN panel](#vpn-panel-in-the-web-ui-vpn-panel)), or the plain one on :9091
- **`transmission-remote -l`** — the wrapper at `bin/transmission-remote` runs the real binary **inside** the container, auto-starting the container if it's not up and reading creds from the container's own env. You never need `transmission-cli` installed on your host.
- **`transmission-vpn-status`** — one-shot health check. Confirms `tun0` is up, your public IP is masked, shows which Nord server you're on, and compares its load to Nord's current top P2P pick.
- **`transmission-vpn-refresh`** — force an immediate switch to Nord's currently-recommended P2P server (bypasses the hourly schedule and load-delta threshold). No-op if you're already on it.
- **`transmission-ship`** — rsync everything in `./data/completed/` to the home-server Pi's Jellyfin library, then remove it locally. Defaults to `/mnt/t7/movies`; pass `--to series` for TV. Use `--dry-run` to preview. Files are removed source-side one at a time as they land, so an interrupted run resumes cleanly with no data lost. Trigger a Jellyfin library scan after (or wait for the next scheduled one). The Pi lives at `rahul@192.168.1.8` — edit `PI_HOST` in the script if that changes.
- Drop `.torrent` files into `./data/watch/` to auto-add. Magnet URIs work via `transmission-remote -a 'magnet:?...'`.
- Finished downloads land in `./data/completed/`.

### Caveat for `transmission-remote -a <file>`

`transmission-remote` runs *inside* the container, so file paths are evaluated container-side. Either drop torrents into `./data/watch/` (the auto-add directory) or reference them under `/data/...` (the repo's `./data/` is bind-mounted there). Magnet URIs work transparently.

## VPN panel in the web UI (`vpn-panel`)

![Transmission web UI with the VPN panel open: connected to ca2092 in Vancouver at 16% load, a Switch to best server button, and a list of Nord's recommended P2P servers with Connect buttons](docs/vpn-panel.png)

http://127.0.0.1:9092 (on the Pi: https://transmission.internal.vaidun.com)
is the regular Transmission web UI with a **VPN** button in the toolbar:
tunnel state, current server, its load and city, the VPN's public IP,
**Switch to best server**, and a picker of Nord's recommended P2P servers,
nearest first or by country. Port 9091 still serves the plain UI.

`refresher/panel.py` proxies to `transmission:9091` and adds
`static/vpn-panel.js` and `.css` to the page. Its API
(`/transmission/web/vpn-api/`) checks the Transmission login. A switch runs
`switch-server.sh`, the same one the hourly refresher uses (a lock stops
both switching at once): it recreates the `transmission` container, so the UI
and torrents drop for about 20 seconds. A server you pick stays until the
hourly refresher finds one at least `LOAD_THRESHOLD_PP` less loaded.

## Auto server refresh (`nordvpn-refresher` sidecar)

The `nordvpn-refresher` service runs once per hour:

1. Queries `api.nordvpn.com/v1/servers/recommendations` filtered to the P2P group for Nord's top pick (which already weighs load + proximity).
2. Compares it to whatever we're currently pinned to.
3. Switches the `transmission` service only if the new server's load is **at least 20 percentage points** lower than the current one's. Otherwise no-op — container-restart churn isn't worth a marginal load drop.

State (which server we're pinned to) lives in `./.refresher-state/` and survives restarts. A switch writes `NORDVPN_SERVER=<server>` to `.env`, so a plain `docker compose up -d` on the host keeps the pinned server; with none pinned, the image connects to Nord's top pick among P2P servers (`NORDVPN_CATEGORY=legacy_p2p`). The image's Nord script ignores `OPENVPN_CONFIG`. Knobs are in the sidecar's `environment:` block in `docker-compose.yml`:

- `REFRESH_INTERVAL_SECS` — how often to check (default `3600`)
- `LOAD_THRESHOLD_PP` — minimum percentage-point load drop required to switch (default `20`)
- `NORDVPN_PROTOCOL` — `udp` or `tcp` (default `udp`)
- `NORD_GROUP_IDENTIFIER` — Nord server group (default `legacy_p2p`)

The sidecar needs `/var/run/docker.sock` mounted in order to recreate the transmission service when switching. That mount effectively gives the sidecar root on the host — only run code you trust in it.

For an immediate switch, use `transmission-vpn-refresh` instead of waiting for the hourly cycle.

## Files

- `docker-compose.yml` — both services (committed, no secrets).
- `.env` / `.env.example` — secrets (gitignored) and template.
- `bin/` — host-side wrappers: `transmission-remote`, `transmission-vpn-status`, `transmission-vpn-refresh`, `transmission-ship`.
- `refresher/` — sidecar `Dockerfile`, `refresh.sh` (loop), `refresh-once.sh` (single iteration; reused by manual refresh).
- `data/`, `config/`, `.refresher-state/` — runtime state (gitignored).
