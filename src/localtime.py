"""Local time helper.

The RTC is kept in UTC (the NTP library writes UTC into it).  Local time is
computed from the timezone offset and optional DST rules configured through
the web setup page and stored in :mod:`config`.  See :mod:`timesetup` for the
code that applies those settings to the NTP library.
"""

import time

from ntp import Ntp


def get_local_time():
    """Return the current local time as an 8-tuple.

    (year, month, mday, hour, minute, second, weekday, yearday)

    Falls back to the raw RTC reading if the NTP layer has not been
    configured yet.
    """
    try:
        return Ntp.time()[:8]
    except Exception:
        return time.localtime()
