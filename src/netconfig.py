"""WiFi station and setup access-point management.

On boot the clock tries to join the configured WiFi network and, in parallel,
brings up a temporary open access point so the setup page can be reached even
before any credentials are known.  The AP stays up for at least
``ap_timeout_s`` and is extended for as long as a client is connected (plus a
short grace period).
"""

import network
import time

import config

_sta = None
_ap = None

_ap_start = 0
_ap_timeout = 300
_last_activity = 0
_last_clients = 0


# ---------------------------------------------------------------------------
# Station interface
# ---------------------------------------------------------------------------

def _sta_if():
    global _sta
    if _sta is None:
        _sta = network.WLAN(network.STA_IF)
    return _sta


def sta_active():
    try:
        return _sta_if().active()
    except Exception:
        return False


def sta_connected():
    try:
        return _sta_if().isconnected()
    except Exception:
        return False


def disconnect():
    try:
        wlan = _sta_if()
        if wlan.isconnected():
            wlan.disconnect()
    except Exception:
        pass


def connect(ssid, password, timeout_s=20, on_wait=None):
    """Connect to ``ssid`` and wait up to ``timeout_s`` seconds.

    ``on_wait(step)`` is called each poll, so the caller can animate an
    indicator while connecting.
    """
    import gc
    gc.collect()

    wlan = _sta_if()
    try:
        wlan.active(True)
    except Exception as e:
        print("netconfig: STA active failed:", e)
        return False

    if wlan.isconnected():
        try:
            if wlan.config("ssid") == ssid:
                return True
        except Exception:
            pass
        try:
            wlan.disconnect()
        except Exception:
            pass
        time.sleep(0.3)

    try:
        wlan.connect(ssid, password)
    except Exception as e:
        print("netconfig: connect failed:", e)
        return False

    deadline = time.ticks_add(time.ticks_ms(), timeout_s * 1000)
    step = 0
    while not wlan.isconnected():
        if time.ticks_diff(deadline, time.ticks_ms()) < 0:
            print("netconfig: connect timeout")
            return False
        if on_wait is not None:
            try:
                on_wait(step)
            except Exception:
                pass
        step += 1
        time.sleep(0.3)

    print("netconfig: connected, IP", wlan.ifconfig()[0])
    return True


def start_station_from_config(cfg=None, timeout_s=10, on_wait=None):
    cfg = cfg or config.get()
    ssid = cfg.get("wifi_ssid", "")
    if not ssid:
        return False
    return connect(ssid, cfg.get("wifi_password", ""), timeout_s=timeout_s, on_wait=on_wait)


def sta_info():
    info = {"active": False, "connected": False, "ssid": "", "ip": "", "rssi": None}
    wlan = _sta_if()
    try:
        info["active"] = wlan.active()
        if info["active"]:
            info["connected"] = wlan.isconnected()
            if info["connected"]:
                try:
                    info["ssid"] = wlan.config("ssid")
                except Exception:
                    pass
                try:
                    info["ip"] = wlan.ipconfig("addr4")[0]
                except Exception:
                    try:
                        info["ip"] = wlan.ifconfig()[0]
                    except Exception:
                        pass
                try:
                    info["rssi"] = wlan.status("rssi")
                except Exception:
                    try:
                        info["rssi"] = wlan.config("rssi")
                    except Exception:
                        pass
    except Exception:
        pass
    return info


# ---------------------------------------------------------------------------
# Access point interface
# ---------------------------------------------------------------------------

def _ap_if():
    global _ap
    if _ap is None:
        _ap = network.WLAN(network.AP_IF)
    return _ap


def ap_active():
    try:
        return _ap_if().active()
    except Exception:
        return False


def start_ap(cfg=None):
    global _ap_start, _ap_timeout, _last_activity, _last_clients

    import gc
    gc.collect()

    cfg = cfg or config.get()
    ap = _ap_if()
    ssid = cfg.get("ap_ssid") or "Wordclock-Setup"
    password = cfg.get("ap_password") or ""
    channel = int(cfg.get("ap_channel", 1) or 1)
    txpower = cfg.get("ap_txpower_dbm", None)

    # Never call scan()/touch the STA interface here: on ESP32-C3 that breaks
    # softAP beacons and DHCP (see micropython discussion #17872).
    kwargs = {"essid": ssid, "channel": channel}
    if txpower:
        kwargs["txpower"] = float(txpower)
    if password:
        kwargs["password"] = password
        kwargs["authmode"] = getattr(network, "AUTH_WPA_WPA2_PSK", 3)
    else:
        kwargs["authmode"] = getattr(network, "AUTH_OPEN", 0)

    try:
        ap.active(True)
        ap.config(**kwargs)
    except Exception as e:
        print("netconfig: AP config failed:", e)

    try:
        ap.ifconfig(("192.168.4.1", "255.255.255.0", "192.168.4.1", "192.168.4.1"))
    except Exception as e:
        print("netconfig: AP ifconfig failed:", e)

    _ap_start = time.time()
    _ap_timeout = int(cfg.get("ap_timeout_s", 300))
    _last_activity = _ap_start
    _last_clients = 0
    live = {}
    for key in ("essid", "channel", "txpower", "authmode", "hidden", "mac"):
        try:
            live[key] = ap.config(key)
        except Exception:
            pass
    print("netconfig: AP up at {} (active={}, secure={}) config={}".format(
        ap.ifconfig()[0], ap.active(), bool(password), live))
    if live.get("essid") != ssid:
        print("netconfig: WARNING AP essid is {!r}, expected {!r}".format(
            live.get("essid"), ssid))
    return ap.active()


def stop_ap():
    try:
        _ap_if().active(False)
    except Exception:
        pass


def ap_clients():
    """Number of clients associated with the setup AP."""
    try:
        stations = _ap_if().status("stations")
        return len(stations) if stations else 0
    except Exception:
        return 0


def note_client(addr=None):
    """Called whenever a client talks to the web server."""
    global _last_activity
    _last_activity = time.time()


def ap_seconds_remaining():
    if not ap_active():
        return 0
    remaining = (_ap_start + _ap_timeout) - time.time()
    return int(remaining) if remaining > 0 else 0


def tick_ap(cfg=None):
    """Shut the AP down once it has outlived its welcome."""
    global _last_activity, _last_clients

    cfg = cfg or config.get()
    if not ap_active():
        return

    now = time.time()
    clients = ap_clients()
    if clients != _last_clients:
        print("netconfig: AP clients =", clients)
        _last_clients = clients
    if clients > 0:
        _last_activity = now

    grace = int(cfg.get("ap_grace_s", 30))
    if now - _ap_start > _ap_timeout and now - _last_activity > grace:
        print("netconfig: AP idle, shutting down")
        stop_ap()


def ap_info():
    info = {"active": False, "ssid": "", "ip": "", "channel": None, "clients": 0}
    wlan = _ap_if()
    try:
        info["active"] = wlan.active()
        if info["active"]:
            try:
                info["ssid"] = wlan.config("essid")
            except Exception:
                pass
            try:
                info["channel"] = wlan.config("channel")
            except Exception:
                pass
            try:
                info["ip"] = wlan.ifconfig()[0]
            except Exception:
                pass
            info["clients"] = ap_clients()
    except Exception:
        pass
    return info
