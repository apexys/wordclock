# Wordclock

A German word clock built from a 12×11 WS2812B matrix driven by an ESP32-C3
running MicroPython. It syncs time over NTP, dims itself based on ambient
light, and is configured from a mobile-friendly web page served by the device.

## Hardware

- **MCU:** ESP32-C3 (MicroPython 1.29+). The WiFi stack needs a large
  contiguous heap allocation at boot — see *ESP32-C3 notes* below.
- **Display:** 12×11 = 132 WS2812B (NeoPixel) LEDs, data on **GPIO1**.
- **Ambient light:** an LDR voltage divider `3V3 → 81 kΩ → GPIO0 → LDR → GND`.
  With this wiring a **bright** room gives a **low** ADC voltage
  (~0.65 V in light, ~3.2 V in the dark).

## First-time setup (no serial needed)

1. Power the clock. On boot it creates an open WiFi network named
   **`Wordclock-Setup`** (kept up for 5 minutes, extended while a client is
   connected).
2. Join it from a phone/laptop. A captive-portal prompt should appear; if not,
   open `http://192.168.4.1`.
   - Keep the device **near the clock** — the setup AP runs at reduced TX
     power (see below), so range is short.
3. On the page, set **WiFi**, then **Time zone** and **NTP** (a sync happens
   automatically once WiFi is up).
4. Once on your network the page is also reachable at the clock's LAN IP.

The clock shows the **WIFI** letters cycling while it has no trusted time, so
you can tell at a glance whether the displayed time is real.

## Configuration

Settings are stored in `config.json` on the device (created on first save) and
edited from the web page:

- **WiFi** — SSID + password.
- **Time** — timezone offset (+ optional EU DST rules).
- **NTP** — server list, timeout, resync interval.
- **Brightness** — see below.
- **Setup network** — the temporary AP's SSID, channel, password, on/off.
- **Device** — reboot, forget WiFi.

### Brightness

`auto` mode linearly interpolates between two brightness limits:

- `brightness_min` at the **dark** sensor level (`ldr_dark_uv`),
- `brightness_max` at the **bright** sensor level (`ldr_bright_uv`),
- then clamps to a `brightness_limit` global maximum.

`manual` mode uses a fixed `brightness_manual` value (still clamped).

The setup page has a ~10 s oscilloscope of the raw sensor reading with both
calibration levels drawn as lines. High-rate sampling only runs while the page
is open; otherwise the sensor is read once per second for the display.

## ESP32-C3 notes (important)

These are hard-won and must be preserved:

- **Never activate the STA interface before/while starting the softAP.**
  Scanning/`network.WLAN(STA_IF).active(True)` around AP bring-up breaks the
  C3's AP beacons and DHCP (micropython#17872). The setup AP therefore uses a
  **fixed channel** and does not scan.
- **AP TX power is lowered to 8.5 dBm** (`ap_txpower_dbm`). At higher power the
  C3 softAP becomes unreliable to join.
- **Bring WiFi up before importing the heavy modules.** `boot.py` starts the
  AP/STA first, then imports `ntp`/`webserver`; otherwise the C3 throws
  `OSError: WiFi Out of Memory`.
- **Stream large responses from flash.** The setup page is streamed in chunks,
  not cached, to avoid exhausting the heap.

## Project layout

```
src/                 firmware, uploaded to the device filesystem
  boot.py            boot: WiFi -> time -> 1 Hz display -> web server loop
  config.py          JSON-backed settings store (+ version migration)
  netconfig.py       station connect + setup-AP lifecycle
  webserver.py       tiny HTTP server, JSON API, captive-portal DNS
  index.html         the setup/config page (mobile-first)
  matrix.py          letter layout + physical LED index mapping
  wordframe.py       time -> words -> pixels
  indicators.py      connection/time-status LED indicators ("WIFI")
  brightness.py      sensor interpolation, global cap, history
  localtime.py       local time helper
  timesetup.py       NTP configuration + sync scheduling (with backoff)
  ntp.py             vendored NTP client (ekondayan/micropython-ntp)
  colors.py          HSL -> RGB
  neopixelsetup.py   NeoPixel driver setup + startup sweep
sync_mpfs.py         host tool: sync src/ with the device over the REPL
```

## Syncing code to the device

```
uv run sync_mpfs.py src /dev/cu.usbmodem101 --upload --reboot
```

- Incremental: only changed files are uploaded (files are hashed on-device in
  small chunks, so large files don't blow the heap).
- `config.json` and `wificredentials.py` are **excluded** so your credentials
  and settings survive code uploads.
- `--download` pulls the device filesystem back; `--diff` shows differences.
- Because `boot.py` runs the main loop, the sync tool interrupts it with
  Ctrl+C to reach the REPL, so always follow a sync with `--reboot`.

## Power

The clock does not use light/deep sleep: deep sleep would reboot and drop the
display, and light sleep would pause the radio. The dominant draw is the WiFi
radio (AP+STA) and the LEDs. If you want to trim idle power, the sensible knobs
are enabling STA modem sleep (`PM_POWERSAVE`) and dropping the CPU to 80 MHz.
