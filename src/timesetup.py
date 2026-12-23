"""NTP / RTC timekeeping.

Applies the settings from :mod:`config` to the NTP library and provides a
small scheduler so the clock does not hammer the NTP servers.  The schedule
is based on elapsed time (``time.time()``), not on matching a wall-clock
second, and each sync is jittered a little to avoid every clock hitting the
pool at the same moment.
"""

import random
import time

from machine import RTC
from ntp import Ntp

import config
from localtime import get_local_time

_rtc = RTC()
_configured = False
_sync_interval = 21600
_last_sync = 0        # device time at the last successful sync
_next_sync = 0        # device time when the next sync is due
_fail_count = 0       # consecutive failed syncs, used for backoff


def _log(msg):
    print("NTP:", msg)


def configure(cfg=None):
    """(Re)apply timezone, DST and NTP settings from the configuration."""
    global _configured, _sync_interval

    cfg = cfg or config.get()

    Ntp.set_datetime_callback(_rtc.datetime)
    Ntp.set_logger_callback(_log)

    hosts = tuple(cfg.get("ntp_hosts") or ())
    if hosts:
        Ntp.set_hosts(hosts)

    try:
        Ntp.set_timezone(int(cfg.get("timezone_hours", 0)),
                         int(cfg.get("timezone_minutes", 0)))
    except Exception as e:
        print("timesetup: invalid timezone, using UTC:", e)
        Ntp.set_timezone(0, 0)

    Ntp.set_ntp_timeout(int(cfg.get("ntp_timeout_s", 1)))

    if cfg.get("dst_enabled"):
        try:
            Ntp.set_dst(tuple(cfg.get("dst_start", (3, 6, 6, 2))),
                        tuple(cfg.get("dst_end", (10, 6, 6, 3))),
                        int(cfg.get("dst_bias_min", 60)))
        except Exception as e:
            print("timesetup: invalid DST rules, disabled:", e)
            Ntp.set_dst()
    else:
        Ntp.set_dst()

    _sync_interval = int(cfg.get("ntp_sync_interval_s", 21600))
    _configured = True


def sync_rtc():
    """Sync the RTC from NTP now. Returns True on success."""
    global _last_sync, _next_sync, _fail_count

    if not _configured:
        configure()

    print("Synchronizing RTC...")
    try:
        Ntp.rtc_sync()
    except Exception as e:
        # Back off so a clock with no internet does not hammer the servers.
        _fail_count += 1
        delay = min(3600, 30 * (2 ** min(_fail_count, 7)))
        _next_sync = time.time() + delay
        print("RTC sync failed ({}), retrying in {}s".format(e, delay))
        return False

    _fail_count = 0
    _last_sync = time.time()
    # Resync after the configured interval plus up to 5 min of jitter so that
    # many clocks do not all contact the pool at the same instant.
    _next_sync = _last_sync + _sync_interval + random.randint(0, 300)
    print("RTC synced:", get_local_time())
    return True


def sync_due():
    """True if the RTC should be synchronized."""
    return _next_sync == 0 or time.time() >= _next_sync


def seconds_since_sync():
    """Seconds since the last successful sync, or None if never synced."""
    if _last_sync == 0:
        return None
    return int(time.time() - _last_sync)


def time_is_set():
    """Heuristic: has the RTC ever been set to a sane date?"""
    try:
        return get_local_time()[0] >= 2020
    except Exception:
        return False
