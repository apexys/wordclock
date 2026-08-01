from machine import RTC
from ntp import Ntp
import time
from localtime import get_local_time

def ntp_log_callback(msg: str):
    print("RTC sync", msg)

_rtc = RTC()

# Initializing
Ntp.set_datetime_callback(_rtc.datetime)
Ntp.set_logger_callback(ntp_log_callback)

# Set a list of valid hostnames/IPs
Ntp.set_hosts(('0.pool.ntp.org', '1.pool.ntp.org', '2.pool.ntp.org'))
# Set timezone to 1 hours and 0 minutes
Ntp.set_timezone(1, 0)
# 2. Base timezone (UTC+1 for Central Europe)
Ntp.set_timezone(1, 0)

# 3. DST Rules for Europe
Ntp.set_dst(
    (Ntp.MONTH_MAR, Ntp.WEEK_LAST, Ntp.WEEKDAY_SUN, 2), # Starts last Sun of Mar at 02:00
    (Ntp.MONTH_OCT, Ntp.WEEK_LAST, Ntp.WEEKDAY_SUN, 3), # Ends last Sun of Oct at 03:00
    60                                                  # +60 minutes bias
)

# Syncing the RTC with the time from the NTP servers
def sync_rtc():
    print("Synchronizing RTC")
    Ntp.rtc_sync()
    print("get_local_time", get_local_time())
    #_rtc.datetime(get_local_time())
    print("RTC", _rtc.datetime())
    print("Locatime", time.localtime())

from wordframe import encode_string
from colors import random_color
from neopixelsetup import np, clear_np


def make_rtc_lights(iter=0):
    idcs = encode_string("RTC")
    for i in idcs:
        np[i] = random_color(i + iter)
    np.write()

make_rtc_lights()
sync_rtc()
clear_np()