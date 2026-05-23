# transmission-vpn

Transmission torrent client running inside Docker, with all traffic forced through NordVPN. If the VPN drops, transmission loses network — no IP leaks.

Based on [haugene/docker-transmission-openvpn](https://haugene.github.io/docker-transmission-openvpn/).

## Setup

1. Copy the env template and fill in real values:

   ```bash
   cp .env.example .env
   $EDITOR .env
   ```

   - `OPENVPN_USERNAME` / `OPENVPN_PASSWORD`: NordVPN **service credentials** (not your account email/password). Generate them at https://my.nordaccount.com/dashboard/nordvpn/manual-setup/
   - `TRANSMISSION_RPC_PASSWORD`: web UI / `transmission-remote` password.

2. Update `LOCAL_NETWORK` in `docker-compose.yml` to match your LAN CIDR (run `ifconfig | grep 'inet '` to find it).

3. Start:

   ```bash
   docker compose up -d
   docker logs -f transmission       # wait for "Initialization Sequence Completed"
   ```

## Verify VPN is active

```bash
docker exec transmission curl -s ifconfig.me      # should be a Nord IP
curl -s ifconfig.me                                # your real IP — must differ
```

## Usage

- Web UI: http://127.0.0.1:9091
- CLI: `transmission-remote 127.0.0.1:9091 -n "admin:$TRANSMISSION_RPC_PASSWORD" -l`
- Drop `.torrent` files into `./data/watch/` to auto-add
- Finished downloads land in `./data/completed/`

## Files

- `docker-compose.yml` — container definition (committed, no secrets)
- `.env` — secrets (gitignored)
- `.env.example` — template
- `data/`, `config/` — runtime state (gitignored)
