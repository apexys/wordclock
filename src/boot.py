# This file is executed on every boot.

import gc
import time
import machine

from neopixelsetup import np

import config
import netconfig
import indicators

_cfg = config.load()

# Bring up WiFi before importing the heavy NTP / webserver modules: creating
# the WiFi interfaces needs a large contiguous allocation, and loading the
# 59 KB ntp.py first causes "WiFi Out of Memory" on the ESP32-C3.
gc.collect()
if _cfg.get("ap_on_boot", True):
    netconfig.start_ap(_cfg)

# Join the saved network, showing the WIFI indicator while connecting.
gc.collect()
if _cfg.get("wifi_ssid"):
    connected = False
    for attempt in range(3):
        connected = netconfig.start_station_from_config(_cfg, on_wait=indicators.wifi_waiting)
        if connected:
            break
        print("netconfig: join attempt", attempt + 1, "failed")
    if connected:
        indicators.wifi_ok()
    else:
        indicators.wifi_fail()
    time.sleep(1)


# Heavier modules, now that WiFi is up.
from wordframe import write_time_to_clock
from colors import hsl_to_rgb
from brightness import read_brightness, sample
import timesetup
import webserver

# Configure the timezone / NTP and try an initial sync.
timesetup.configure(_cfg)
if netconfig.sta_connected():
    timesetup.sync_rtc()


def getcolor(hour, minute, second, word, count):
    # Lightness = brightness / 2 keeps the colours saturated.
    lightness = read_brightness() / 2.0
    h = hour % 12
    h += (minute / 60.0) + (second / 3600.0)
    if h < 6:
        hue = (2.0 / 3.0 - h / 9.0) % 1.0
    else:
        hue = ((h - 6) / 9.0) % 1.0
    # Spread the fade over a fixed hue span regardless of how many words the
    # current phrase has, so short and long phrases look alike.
    step = 0.12 / (count - 1) if count > 1 else 0.0
    hue = (hue + word * step) % 1.0
    return hsl_to_rgb(hue, 1.0, lightness)


# --- 1 Hz display ----------------------------------------------------------
_wifi_tick = 0


def update_time(timer):
    global _wifi_tick
    # Until the RTC has been synced the displayed time cannot be trusted, so
    # show the WIFI indicator instead of a (wrong) time.
    if timesetup.time_is_set():
        write_time_to_clock(np, getcolor=getcolor)
        np.write()
    else:
        indicators.wifi_waiting(_wifi_tick)
        _wifi_tick += 1


update_time(None)
tim0 = machine.Timer(0)
tim0.init(period=1000, mode=machine.Timer.PERIODIC, callback=update_time)


# --- main loop: serve the setup page + periodic housekeeping ---------------
_server = webserver.WebServer(captive_dns=bool(_cfg.get("ap_on_boot", True)))
try:
    _server.start()
except Exception as e:
    print("webserver: failed to start:", e)


# Next automatic reconnect attempt (used when the connection drops later).
_reconnect_at = time.ticks_add(time.ticks_ms(), 60000)


def _housekeeping():
    global _reconnect_at

    # Drop the setup AP once it has been up long enough with no clients.
    netconfig.tick_ap(_cfg)

    if netconfig.sta_connected():
        # Resync NTP from the main loop (never from the timer callback).
        if timesetup.sync_due():
            timesetup.sync_rtc()
        return

    # Connection lost (or never established): try to rejoin every 60 s.
    if _cfg.get("wifi_ssid") and time.ticks_diff(time.ticks_ms(), _reconnect_at) >= 0:
        _reconnect_at = time.ticks_add(time.ticks_ms(), 60000)
        print("netconfig: attempting reconnect")
        if netconfig.connect(_cfg.get("wifi_ssid", ""),
                             _cfg.get("wifi_password", ""),
                             timeout_s=15, on_wait=indicators.wifi_waiting):
            indicators.wifi_ok()
            timesetup.sync_rtc()
        else:
            print("netconfig: reconnect failed")


try:
    while True:
        # The display reads brightness once a second via the LED timer; only
        # sample the sensor fast (~10 Hz) while the setup page is watching.
        if webserver.light_active():
            _server.poll(0.1)
            sample()
        else:
            _server.poll(1.0)
        _housekeeping()
        if webserver.reboot_requested():
            print("Rebooting on request")
            time.sleep(0.5)
            machine.reset()
except KeyboardInterrupt:
    print("Web server stopped - REPL available")
