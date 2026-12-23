"""Tiny HTTP server + JSON API for on-device configuration.

The server is designed to run inside the main loop (call :meth:`WebServer.poll`
repeatedly) so it does not need threads.  It serves the mobile-friendly setup
page (``index.html``) and a small JSON API that the page talks to.

It also optionally answers DNS queries with the AP's own address so that a
phone that joins the setup network is redirected to the page (captive portal).
"""

import json
import os
import select
import socket
import time

import config
import netconfig
import timesetup
from brightness import read_brightness, read_raw_uv, history as light_history, clear_history
from localtime import get_local_time

INDEX_FILE = "index.html"
PORT = 80

_reboot_pending = False
_last_light = 0        # last time /api/light was requested


def light_active(window=2.0):
    """True while the setup page is polling the light sensor."""
    return _last_light != 0 and (time.time() - _last_light) < window


class _File:
    """Marker for a response that is streamed from a file (keeps RAM low)."""

    def __init__(self, path, content_type):
        self.path = path
        self.content_type = content_type


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def reboot_requested():
    return _reboot_pending


def _iso(t):
    try:
        return "%04d-%02d-%02dT%02d:%02d:%02d" % (t[0], t[1], t[2], t[3], t[4], t[5])
    except Exception:
        return ""


def _clamp(value, low, high):
    try:
        value = float(value)
    except (TypeError, ValueError):
        value = low
    return max(low, min(high, value))


def _ok(obj):
    if obj is None:
        obj = {}
    obj["ok"] = True
    return 200, "application/json", json.dumps(obj).encode()


def _err(message, code=400):
    return code, "application/json", json.dumps({"ok": False, "error": message}).encode()


# ---------------------------------------------------------------------------
# Status + actions
# ---------------------------------------------------------------------------

def _status():
    cfg = config.get()
    try:
        now = get_local_time()
        local = _iso(now)
        time_set = now[0] >= 2020
    except Exception:
        local, time_set = "", False

    try:
        raw = read_raw_uv()
    except Exception:
        raw = None
    try:
        value = read_brightness()
    except Exception:
        value = None

    return {
        "device": {
            "name": cfg.get("device_name", "Wordclock"),
            "uptime_s": time.ticks_ms() // 1000,
        },
        "wifi": {
            "sta": netconfig.sta_info(),
            "ap": netconfig.ap_info(),
            "configured": bool(cfg.get("wifi_ssid")),
            "configured_ssid": cfg.get("wifi_ssid", ""),
        },
        "setup": {
            "ssid": cfg.get("ap_ssid", "Wordclock-Setup"),
            "password_set": bool(cfg.get("ap_password")),
            "channel": cfg.get("ap_channel", 0),
            "active_channel": netconfig.ap_info().get("channel"),
            "on_boot": bool(cfg.get("ap_on_boot", True)),
        },
        "time": {
            "local": local,
            "set": time_set,
            "timezone_hours": cfg.get("timezone_hours", 0),
            "timezone_minutes": cfg.get("timezone_minutes", 0),
            "dst": bool(cfg.get("dst_enabled", False)),
        },
        "ntp": {
            "hosts": cfg.get("ntp_hosts", []),
            "timeout_s": cfg.get("ntp_timeout_s", 3),
            "interval_s": cfg.get("ntp_sync_interval_s", 21600),
            "seconds_since_sync": timesetup.seconds_since_sync(),
        },
        "brightness": {
            "mode": cfg.get("brightness_mode", "auto"),
            "manual": cfg.get("brightness_manual", 0.5),
            "min": cfg.get("brightness_min", 0.25),
            "max": cfg.get("brightness_max", 0.66),
            "limit": cfg.get("brightness_limit", 1.0),
            "dark_uv": cfg.get("ldr_dark_uv", 3170000),
            "bright_uv": cfg.get("ldr_bright_uv", 650000),
            "raw_uv": raw,
            "value": value,
        },
        "ap_seconds_remaining": netconfig.ap_seconds_remaining(),
    }


def _api_light():
    global _last_light
    if not light_active():
        clear_history()
    _last_light = time.time()

    cfg = config.get()
    try:
        raw = read_raw_uv()
    except Exception:
        raw = None
    try:
        value = read_brightness()
    except Exception:
        value = None
    return {
        "uv": light_history(),
        "now_uv": raw,
        "value": value,
        "dark_uv": cfg.get("ldr_dark_uv", 3170000),
        "bright_uv": cfg.get("ldr_bright_uv", 650000),
        "mode": cfg.get("brightness_mode", "auto"),
    }


def _api_wifi(data):
    ssid = str(data.get("ssid", "")).strip()
    password = str(data.get("password", ""))
    if not ssid:
        return _err("Please enter a network name (SSID).")

    connected = netconfig.connect(ssid, password, timeout_s=20)
    if not connected:
        return _err("Could not connect to '%s'. Check the password and try again." % ssid)

    config.update(wifi_ssid=ssid, wifi_password=password)
    timesetup.sync_rtc()
    info = netconfig.sta_info()
    return _ok({"connected": True, "ssid": ssid, "ip": info.get("ip", "")})


def _api_wifi_forget():
    config.update(wifi_ssid="", wifi_password="")
    netconfig.disconnect()
    return _ok({"forgotten": True})


def _api_ap(data):
    kwargs = {}
    if "channel" in data:
        kwargs["ap_channel"] = int(data.get("channel", 0))
    if "ssid" in data:
        ssid = str(data.get("ssid", "")).strip()
        kwargs["ap_ssid"] = ssid or "Wordclock-Setup"
    if "password" in data:
        kwargs["ap_password"] = str(data.get("password", ""))
    if "on_boot" in data:
        kwargs["ap_on_boot"] = bool(data.get("on_boot"))
    config.update(**kwargs)
    # Changing the SSID/channel drops the current AP client, so apply on reboot.
    return _ok({"restart_required": True})


def _api_timezone(data):
    hours = int(data.get("hours", 0))
    minutes = int(data.get("minutes", 0))
    dst = bool(data.get("dst", False))
    config.update(timezone_hours=hours, timezone_minutes=minutes, dst_enabled=dst)
    timesetup.configure(config.get())
    return _ok({"timezone_hours": hours, "timezone_minutes": minutes, "dst": dst})


def _api_sync():
    if not netconfig.sta_connected():
        return _err("No WiFi connection yet. Configure WiFi first.")
    if not timesetup.sync_rtc():
        return _err("NTP sync failed. Check the NTP servers and the internet connection.")
    return _ok({"local": _iso(get_local_time())})


def _api_ntp(data):
    hosts = data.get("hosts")
    if isinstance(hosts, str):
        hosts = [h.strip() for h in hosts.split(",") if h.strip()]
    elif isinstance(hosts, list):
        hosts = [str(h).strip() for h in hosts if str(h).strip()]
    else:
        hosts = []
    if not hosts:
        return _err("Please provide at least one NTP server.")

    timeout_s = int(data.get("timeout_s", 3))
    interval_s = int(data.get("interval_s", 21600))

    config.update(ntp_hosts=hosts, ntp_timeout_s=timeout_s, ntp_sync_interval_s=interval_s)
    timesetup.configure(config.get())

    tested = None
    if data.get("test") and netconfig.sta_connected():
        tested = timesetup.sync_rtc()

    return _ok({"hosts": hosts, "tested": tested})


def _api_brightness(data):
    mode = data.get("mode", "auto")
    if mode not in ("auto", "manual"):
        mode = "auto"

    manual = _clamp(data.get("manual", 0.5), 0.0, 1.0)
    minimum = _clamp(data.get("min", 0.25), 0.0, 1.0)
    maximum = _clamp(data.get("max", 0.66), 0.0, 1.0)
    limit = _clamp(data.get("limit", 1.0), 0.0, 1.0)

    config.update(
        brightness_mode=mode,
        brightness_manual=manual,
        brightness_min=minimum,
        brightness_max=maximum,
        brightness_limit=limit,
        ldr_dark_uv=int(data.get("dark_uv", 3170000)),
        ldr_bright_uv=int(data.get("bright_uv", 650000)),
    )
    return _ok({"mode": mode, "manual": manual, "min": minimum, "max": maximum, "limit": limit})


def _api_reboot():
    global _reboot_pending
    _reboot_pending = True
    return _ok({"rebooting": True})


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def _route(method, path, headers, body):
    path = path.split("?", 1)[0]

    if method == "GET":
        if path == "/api/status":
            return _ok(_status())
        if path == "/api/light":
            return _ok(_api_light())
        # Everything else (including captive-portal probes) gets the page.
        return 200, "text/html; charset=utf-8", _File(INDEX_FILE, "text/html; charset=utf-8")

    if method == "POST":
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            return _err("Invalid request body.", 400)
        if not isinstance(data, dict):
            data = {}

        if path == "/api/wifi":
            return _api_wifi(data)
        if path == "/api/wifi/forget":
            return _api_wifi_forget()
        if path == "/api/ap":
            return _api_ap(data)
        if path == "/api/timezone":
            return _api_timezone(data)
        if path == "/api/sync":
            return _api_sync()
        if path == "/api/ntp":
            return _api_ntp(data)
        if path == "/api/brightness":
            return _api_brightness(data)
        if path == "/api/reboot":
            return _api_reboot()
        return _err("Unknown endpoint.", 404)

    return _err("Method not allowed.", 405)


# ---------------------------------------------------------------------------
# HTTP plumbing
# ---------------------------------------------------------------------------

def _read_request(conn):
    data = b""
    while b"\r\n\r\n" not in data and len(data) < 8192:
        try:
            chunk = conn.recv(512)
        except OSError:
            return None
        if not chunk:
            break
        data += chunk
    if not data:
        return None

    head, _, rest = data.partition(b"\r\n\r\n")
    text = head.decode("utf-8", "replace")
    lines = text.split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) < 2:
        return None

    method = parts[0].upper()
    path = parts[1]
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()

    try:
        content_length = int(headers.get("content-length", "0"))
    except ValueError:
        content_length = 0

    body = rest
    while len(body) < content_length:
        try:
            chunk = conn.recv(512)
        except OSError:
            break
        if not chunk:
            break
        body += chunk

    return method, path, headers, body


_REASONS = {
    200: "OK",
    400: "Bad Request",
    404: "Not Found",
    405: "Method Not Allowed",
    500: "Internal Server Error",
}


def _send_all(conn, data):
    """Send all of ``data``; returns the number of bytes actually sent."""
    total = len(data)
    sent = 0
    while sent < total:
        try:
            n = conn.send(data[sent:sent + 1024])
        except OSError as e:
            print("webserver: send error at {}/{}: {}".format(sent, total, e))
            break
        if not n:
            print("webserver: send stalled at {}/{}".format(sent, total))
            break
        sent += n
    return sent


def _send_file(conn, file_response):
    """Stream a file to the client in small chunks (low RAM usage)."""
    path = file_response.path
    try:
        size = os.stat(path)[6]
    except OSError:
        size = 0
    if not size:
        _send(conn, 404, "text/plain; charset=utf-8", b"Setup page not found.")
        return

    head = ("HTTP/1.1 200 OK\r\n"
            "Content-Type: %s\r\n"
            "Content-Length: %d\r\n"
            "Cache-Control: no-store\r\n"
            "Connection: close\r\n\r\n") % (file_response.content_type, size)
    if _send_all(conn, head.encode("utf-8")) < len(head):
        return

    # Reclaim any free memory before streaming the body.
    try:
        import gc
        gc.collect()
    except Exception:
        pass

    try:
        with open(path, "rb") as f:
            while True:
                chunk = f.read(512)
                if not chunk:
                    break
                if _send_all(conn, chunk) < len(chunk):
                    break
    except OSError as e:
        print("webserver: file send error:", e)


def _send(conn, code, content_type, payload):
    if isinstance(payload, _File):
        _send_file(conn, payload)
        return
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    head = ("HTTP/1.1 %d %s\r\n"
            "Content-Type: %s\r\n"
            "Content-Length: %d\r\n"
            "Cache-Control: no-store\r\n"
            "Connection: close\r\n\r\n") % (
        code, _REASONS.get(code, "OK"), content_type, len(payload))

    sent = _send_all(conn, head.encode("utf-8"))
    if sent < len(head):
        print("webserver: header send incomplete ({}/{})".format(sent, len(head)))
        return
    sent = _send_all(conn, payload)
    if sent < len(payload):
        print("webserver: body send incomplete ({}/{})".format(sent, len(payload)))


class _CaptiveDNS:
    """Answer every DNS query with the AP address."""

    def __init__(self, ip="192.168.4.1"):
        self._ip = bytes(int(part) for part in ip.split("."))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.sock.bind(("0.0.0.0", 53))

    @staticmethod
    def _qname(data):
        parts = []
        i = 12
        while i < len(data) and data[i] != 0:
            n = data[i]
            parts.append(data[i + 1:i + 1 + n].decode("ascii", "replace"))
            i += n + 1
        return ".".join(parts)

    def handle(self):
        try:
            data, addr = self.sock.recvfrom(512)
        except OSError:
            return
        if len(data) < 12:
            return

        if config.get("debug_log"):
            print("captive-dns:", self._qname(data), "from", addr[0])

        # Walk the QNAME to find the end of the question section.
        i = 12
        while i < len(data) and data[i] != 0:
            i += data[i] + 1
        question_end = i + 1 + 4
        if question_end > len(data):
            return

        question = data[12:question_end]
        header = (data[0:2] + b"\x81\x80" + data[4:6] +
                  b"\x00\x01" + b"\x00\x00" + b"\x00\x00")
        answer = (b"\xc0\x0c" + b"\x00\x01" + b"\x00\x01" +
                  b"\x00\x00\x00\x3c" + b"\x00\x04" + self._ip)
        try:
            self.sock.sendto(header + question + answer, addr)
        except OSError:
            pass


class WebServer:
    def __init__(self, port=PORT, captive_dns=False):
        self.port = port
        self._sock = None
        self._dns = None
        if captive_dns:
            try:
                self._dns = _CaptiveDNS()
                print("webserver: captive portal DNS enabled")
            except Exception as e:
                print("webserver: captive portal DNS disabled:", e)
                self._dns = None

    def start(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except Exception:
            pass
        sock.bind(("0.0.0.0", self.port))
        sock.listen(4)
        sock.setblocking(False)
        self._sock = sock
        print("webserver: listening on port", self.port)

    def poll(self, timeout=1.0):
        if self._sock is None:
            return
        watched = [self._sock]
        if self._dns is not None and netconfig.ap_active():
            watched.append(self._dns.sock)
        try:
            readable, _, _ = select.select(watched, [], [], timeout)
        except OSError:
            readable = []

        for sock in readable:
            if sock is self._sock:
                self._accept()
            elif self._dns is not None and sock is self._dns.sock:
                self._dns.handle()

    def _accept(self):
        try:
            conn, addr = self._sock.accept()
        except OSError:
            return
        try:
            self._handle(conn, addr)
        except Exception as e:
            print("webserver: request error:", e)
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _handle(self, conn, addr):
        conn.settimeout(3)
        request = _read_request(conn)
        if request is None:
            return
        method, path, headers, body = request

        netconfig.note_client(addr)
        client = addr[0] if addr else "?"
        if config.get("debug_log"):
            try:
                import gc
                print("webserver:", method, path, "from", client, "free", gc.mem_free())
            except Exception:
                print("webserver:", method, path, "from", client)

        try:
            code, content_type, payload = _route(method, path, headers, body)
        except Exception as e:
            code, content_type, payload = _err("Internal error: %s" % e, 500)

        _send(conn, code, content_type, payload)
