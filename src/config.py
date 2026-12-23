"""Persistent configuration for the word clock.

Settings are stored as JSON in ``config.json`` on the device filesystem.
On first boot the module falls back to the defaults below and, for backwards
compatibility, imports the legacy ``wificredentials.py`` module if present.

The module keeps a single in-memory copy of the config so that the LED
refresh loop does not have to re-read the flash on every tick. Call
:func:`update` (or :func:`save`) after changing values.
"""

import json
import os

CONFIG_PATH = "config.json"
TMP_PATH = "config.json.tmp"

CONFIG_VERSION = 3

DEFAULTS = {
    "config_version": CONFIG_VERSION,

    # --- WiFi ---------------------------------------------------------
    "wifi_ssid": "",
    "wifi_password": "",

    # --- Time / timezone ---------------------------------------------
    # Offset from UTC. DST uses the generic rules below (defaults: Europe).
    "timezone_hours": 1,
    "timezone_minutes": 0,
    "dst_enabled": True,
    "dst_start": [3, 6, 6, 2],    # month, week(1-6), weekday(0=Mon..6=Sun), hour
    "dst_end": [10, 6, 6, 3],
    "dst_bias_min": 60,

    # --- NTP ----------------------------------------------------------
    "ntp_hosts": ["0.pool.ntp.org", "1.pool.ntp.org", "2.pool.ntp.org"],
    "ntp_timeout_s": 3,
    "ntp_sync_interval_s": 21600,   # resync every 6 hours

    # --- Brightness / LDR ---------------------------------------------
    # Divider: 3V3 -- 81k -- pin0 -- LDR -- GND, so BRIGHT = LOW voltage.
    "brightness_mode": "auto",       # "auto" (LDR) or "manual"
    "brightness_manual": 0.5,        # 0.0 - 1.0
    "brightness_min": 0.25,          # display brightness at the DARK end
    "brightness_max": 0.66,          # display brightness at the BRIGHT end
    "brightness_limit": 1.0,         # global cap on display brightness
    "ldr_dark_uv": 3170000,          # ADC reading (uV) in the dark
    "ldr_bright_uv": 650000,         # ADC reading (uV) in bright light

    # --- Setup access point -------------------------------------------
    "device_name": "Wordclock",
    "debug_log": False,             # verbose per-request serial logging
    "ap_on_boot": True,
    "ap_ssid": "Wordclock-Setup",
    "ap_password": "",              # empty = open network
    # ESP32-C3: activating the STA interface before/while starting the softAP
    # breaks beacons + DHCP, so the channel is fixed (no pre-AP scan).
    "ap_channel": 1,
    # Lower TX power works around C3 softAP/RF issues (default radio is 20 dBm).
    "ap_txpower_dbm": 8.5,
    "ap_timeout_s": 300,            # keep the AP up at least this long
    "ap_grace_s": 30,               # ... and this long after the last client
    "captive_portal": True,
}

_cfg = None


def _merge_defaults(stored):
    cfg = dict(DEFAULTS)
    if isinstance(stored, dict):
        cfg.update(stored)
    return cfg


def _migrate(cfg, version):
    """Apply one-time upgrades to older stored configurations."""
    if version < 2:
        # v1 assumed BRIGHT = high voltage and used 10%-100% limits. The real
        # divider is the opposite (bright = low voltage), so reset those
        # defaults if they were never customised.
        if cfg.get("ldr_dark_uv") == 10000 and cfg.get("ldr_bright_uv") == 3000000:
            cfg["ldr_dark_uv"] = DEFAULTS["ldr_dark_uv"]
            cfg["ldr_bright_uv"] = DEFAULTS["ldr_bright_uv"]
        if cfg.get("brightness_min") == 0.1 and cfg.get("brightness_max") == 1.0:
            cfg["brightness_min"] = DEFAULTS["brightness_min"]
            cfg["brightness_max"] = DEFAULTS["brightness_max"]

    if version < 3:
        # v2 used a 1 second NTP timeout, which is too tight for a slow first
        # lookup; raise it unless it was customised.
        if cfg.get("ntp_timeout_s") == 1:
            cfg["ntp_timeout_s"] = DEFAULTS["ntp_timeout_s"]

    cfg["config_version"] = CONFIG_VERSION
    print("config: migrated to v{}".format(CONFIG_VERSION))
    save(cfg)
    return cfg


def load(force=False):
    """Return the current configuration, reading it from flash if needed."""
    global _cfg
    if _cfg is not None and not force:
        return _cfg

    stored = None
    try:
        with open(CONFIG_PATH) as f:
            stored = json.load(f)
    except (OSError, ValueError):
        stored = None

    if stored is None:
        # First boot / migration: pull credentials from the legacy module.
        try:
            import wificredentials
            stored = {
                "wifi_ssid": getattr(wificredentials, "WIFI_SSID", ""),
                "wifi_password": getattr(wificredentials, "WIFI_PASS", ""),
            }
            print("config: migrated wificredentials.py")
        except ImportError:
            pass

    _cfg = _merge_defaults(stored)
    if isinstance(stored, dict) and stored.get("config_version", 1) < CONFIG_VERSION:
        _migrate(_cfg, stored.get("config_version", 1))
    return _cfg


def get(key=None, default=None):
    """Return the whole config dict, or a single value."""
    cfg = load()
    if key is None:
        return cfg
    return cfg.get(key, default)


def save(cfg=None):
    """Write the configuration to flash atomically."""
    global _cfg
    if cfg is None:
        cfg = load()
    _cfg = cfg
    try:
        with open(TMP_PATH, "w") as f:
            json.dump(cfg, f)
        try:
            os.remove(CONFIG_PATH)
        except OSError:
            pass
        os.rename(TMP_PATH, CONFIG_PATH)
        return True
    except OSError as e:
        print("config: save failed:", e)
        return False


def update(**kwargs):
    """Update one or more values and persist them."""
    cfg = load()
    cfg.update(kwargs)
    save(cfg)
    return cfg


def reset():
    """Delete the stored configuration and return to the defaults."""
    global _cfg
    try:
        os.remove(CONFIG_PATH)
    except OSError:
        pass
    _cfg = None
    return load(force=True)
