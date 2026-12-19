#!/usr/bin/env python3
"""vpn-panel: the Transmission web UI, plus a NordVPN panel in its toolbar.

Listens on :9092 and proxies everything to transmission:9091 unchanged,
except that the UI page gets vpn-panel.js/.css added. The panel's API lives
under /transmission/web/vpn-api/, beside the UI, so the browser sends the
Transmission login it already has; the API checks it against the same RPC
credentials.

  GET  vpn-api/status            tunnel, current server + load, Nord's best pick
  GET  vpn-api/countries         Nord countries, for the picker
  GET  vpn-api/servers?country=  Nord's recommended P2P servers (nearest if no country)
  POST vpn-api/switch            {"hostname": "us123.nordvpn.com"} or {"best": true}

A switch runs switch-server.sh (shared with the hourly refresher), which
recreates the transmission container, so the UI drops for ~20 s.
"""

import base64
import hmac
import http.client
import http.server
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request

UPSTREAM = (os.environ.get("TRANSMISSION_HOST", "transmission"), 9091)
CONTAINER = os.environ.get("TRANSMISSION_CONTAINER", "transmission")
LISTEN_PORT = int(os.environ.get("PANEL_PORT", "9092"))
RPC_USER = os.environ.get("TRANSMISSION_RPC_USERNAME", "")
RPC_PASS = os.environ.get("TRANSMISSION_RPC_PASSWORD", "")
GROUP = os.environ.get("NORD_GROUP_IDENTIFIER", "legacy_p2p")
STATE_FILE = os.path.join(os.environ.get("STATE_DIR", "/state"), "current-server")
STATIC_DIR = os.environ.get("PANEL_STATIC_DIR", "/usr/local/share/vpn-panel")
SWITCH = "/usr/local/bin/switch-server.sh"
NORD_API = "https://api.nordvpn.com/v1"

WEB = "/transmission/web/"
API = WEB + "vpn-api/"
INDEX_PATHS = {WEB, WEB + "index.html"}
STATIC = {"vpn-panel.js": "text/javascript", "vpn-panel.css": "text/css"}
INJECT = (b'<link href="./vpn-panel.css" rel="stylesheet" />'
          b'<script src="./vpn-panel.js" defer></script>')
HOST_RE = re.compile(r"^[a-z]{2}[0-9]+\.nordvpn\.com$")
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
              "te", "trailer", "transfer-encoding", "upgrade", "content-length"}


# --- small TTL cache --------------------------------------------------------

_cache = {}
_cache_lock = threading.Lock()


def cached(key, ttl, fn):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = fn()
    with _cache_lock:
        _cache[key] = (now, value)
    return value


# --- Nord API ---------------------------------------------------------------

def nord(path, params):
    url = f"{NORD_API}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.load(resp)


def summarize(server):
    country = server["locations"][0]["country"]
    return {
        "hostname": server["hostname"],
        "load": server["load"],
        "city": country["city"]["name"],
        "country": country["name"],
        "code": country["code"],
    }


def recommendations(country_id=None, limit=25):
    params = {"filters[servers_groups][identifier]": GROUP, "limit": limit}
    if country_id:
        params["filters[country_id]"] = country_id
    return [summarize(s) for s in nord("/servers/recommendations", params)]


def all_servers():
    """Every Nord server, slimmed to what we show (~900 KB). Nord's API
    ignores filters[hostname] (it returns an arbitrary server), so a single
    server's load has to come from the full list."""
    fields = ["hostname", "load", "locations.country.name",
              "locations.country.code", "locations.country.city.name"]
    params = [("limit", 20000)] + [(f"fields[servers.{f}]", "") for f in fields]
    url = f"{NORD_API}/servers?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=20) as resp:
        return {s["hostname"]: s for s in json.load(resp) if s.get("locations")}


def server_info(hostname):
    found = cached("all-servers", 120, all_servers).get(hostname)
    return summarize(found) if found else {"hostname": hostname}


def countries():
    rows = nord("/servers/countries", {})
    return sorted(({"id": c["id"], "name": c["name"], "code": c["code"]} for c in rows),
                  key=lambda c: c["name"])


# --- the transmission container ---------------------------------------------

def run(args, timeout=10):
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (subprocess.TimeoutExpired, OSError):
        return ""


def in_container(*args, timeout=10):
    return run(["docker", "exec", CONTAINER, *args], timeout)


def tunnel():
    running = run(["docker", "inspect", "-f", "{{.State.Running}}", CONTAINER]) == "true"
    if not running:
        return {"running": False, "tun": None, "server": None, "ip": None}
    tun = None
    m = re.search(r"inet (\S+)", in_container("ip", "-o", "-4", "addr", "show", "tun0"))
    if m:
        tun = m.group(1)
    server = None
    m = re.search(r"--config \S*?([a-z]{2}[0-9]+\.nordvpn\.com)", in_container("ps", "-ww", "-eo", "args"))
    if m:
        server = m.group(1)
    ip = None
    if tun and server:
        ip = cached(("ip", server, tun), 300,
                    lambda: in_container("curl", "-s", "-m", "5", "https://ifconfig.me") or None)
    return {"running": True, "tun": tun, "server": server, "ip": ip}


# --- switching ----------------------------------------------------------------

_switch = {"active": False, "target": None, "started": None, "finished": None,
           "ok": None, "log": ""}
_switch_lock = threading.Lock()


def start_switch(hostname):
    with _switch_lock:
        if _switch["active"]:
            return False
        _switch.update(active=True, target=hostname, started=time.time(),
                       finished=None, ok=None, log="")

    def work():
        try:
            out = subprocess.run([SWITCH, hostname], capture_output=True, text=True, timeout=300)
            ok, log = out.returncode == 0, (out.stdout + out.stderr)[-2000:]
        except subprocess.TimeoutExpired:
            ok, log = False, "switch timed out after 300 s"
        with _switch_lock:
            _switch.update(active=False, finished=time.time(), ok=ok, log=log)
        with _cache_lock:
            _cache.clear()

    threading.Thread(target=work, daemon=True).start()
    return True


def status():
    with _switch_lock:
        switching = _switch["active"]
    # Mid-switch the container is being recreated and docker exec just hangs.
    t = ({"running": False, "tun": None, "server": None, "ip": None}
         if switching else tunnel())
    current = None
    if t["server"]:
        try:
            current = cached(("server", t["server"]), 60, lambda: server_info(t["server"]))
        except Exception:
            current = {"hostname": t["server"]}
    try:
        best = cached("best", 120, lambda: (recommendations(limit=1) or [None])[0])
    except Exception:
        best = None
    try:
        with open(STATE_FILE) as f:
            pinned = f.read().strip() or None
    except OSError:
        pinned = None
    with _switch_lock:
        switch = dict(_switch)
    return {
        "connected": bool(t["running"] and t["tun"]),
        "container_running": t["running"],
        "tunnel_ip": t["tun"],
        "public_ip": t["ip"],
        "server": current,
        "best": best,
        "pinned": pinned,
        "switch": switch,
    }


# --- HTTP ---------------------------------------------------------------------

class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "vpn-panel"

    def log_message(self, fmt, *args):  # access log only for errors
        pass

    def log_error(self, fmt, *args):
        print(f"[{self.log_date_time_string()}] {fmt % args}", flush=True)

    def send_body(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code, obj):
        self.send_body(code, json.dumps(obj).encode(), "application/json")

    def authorized(self):
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            user, _, password = base64.b64decode(header[6:]).decode().partition(":")
        except Exception:
            return False
        return (hmac.compare_digest(user, RPC_USER) and hmac.compare_digest(password, RPC_PASS))

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def handle_any(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith(API):
            return self.api(path[len(API):])
        name = path[len(WEB):] if path.startswith(WEB) else None
        if name in STATIC and self.command in ("GET", "HEAD"):
            with open(os.path.join(STATIC_DIR, name), "rb") as f:
                return self.send_body(200, f.read(), STATIC[name] + "; charset=utf-8")
        return self.proxy(path)

    do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_OPTIONS = handle_any

    def api(self, route):
        if not self.authorized():
            self.body()
            return self.send_body(401, b"login required", "text/plain",
                                  {"WWW-Authenticate": 'Basic realm="Transmission"'})
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        try:
            if route == "status" and self.command == "GET":
                return self.send_json(200, status())
            if route == "countries" and self.command == "GET":
                return self.send_json(200, cached("countries", 86400, countries))
            if route == "servers" and self.command == "GET":
                country = (query.get("country") or [""])[0]
                if country and not country.isdigit():
                    return self.send_json(400, {"error": "country must be a Nord country id"})
                return self.send_json(200, cached(("servers", country), 60,
                                                  lambda: recommendations(country or None)))
            if route == "switch" and self.command == "POST":
                req = json.loads(self.body() or b"{}")
                if req.get("best"):
                    best = recommendations(limit=1)
                    if not best:
                        return self.send_json(502, {"error": "Nord returned no recommendation"})
                    hostname = best[0]["hostname"]
                else:
                    hostname = str(req.get("hostname", ""))
                if not HOST_RE.match(hostname):
                    return self.send_json(400, {"error": f"not a Nord server: {hostname!r}"})
                if not start_switch(hostname):
                    return self.send_json(409, {"error": "a switch is already running"})
                return self.send_json(202, {"switching_to": hostname})
        except Exception as e:  # Nord API down, bad JSON, ...
            self.log_error("api %s: %r", route, e)
            return self.send_json(502, {"error": str(e)})
        return self.send_json(404, {"error": "unknown endpoint"})

    def proxy(self, path):
        body = self.body()
        inject = self.command == "GET" and path in INDEX_PATHS
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
        if inject:
            headers.pop("Accept-Encoding", None)
            headers.pop("If-None-Match", None)
            headers.pop("If-Modified-Since", None)
        try:
            conn = http.client.HTTPConnection(*UPSTREAM, timeout=60)
            conn.request(self.command, self.path, body=body or None, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            conn.close()
        except OSError:
            return self.send_body(502, b"Transmission is not answering (restarting after a VPN switch?). "
                                       b"Reload in a few seconds.", "text/plain")
        if inject and resp.status == 200 and b"</head>" in data:
            data = data.replace(b"</head>", INJECT + b"</head>", 1)
        self.send_response(resp.status, resp.reason)
        for k, v in resp.getheaders():
            if k.lower() not in HOP_BY_HOP:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)


def main():
    if not RPC_USER or not RPC_PASS:
        raise SystemExit("TRANSMISSION_RPC_USERNAME / TRANSMISSION_RPC_PASSWORD must be set")
    server = http.server.ThreadingHTTPServer(("0.0.0.0", LISTEN_PORT), Handler)
    server.daemon_threads = True
    print(f"vpn-panel on :{LISTEN_PORT}, proxying {UPSTREAM[0]}:{UPSTREAM[1]}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
