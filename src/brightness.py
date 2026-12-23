"""Brightness handling + ambient-light history.

The clock has an LDR wired as a voltage divider (3V3 -- 81k -- pin0 -- LDR --
GND), so a *brighter* room gives a *lower* ADC reading.  Brightness is a
linear interpolation between two configurable limits: one at the dark
calibration point, one at the bright calibration point.  A global maximum then
caps the result.

A rolling history of raw readings is kept for the oscilloscope view on the
setup page.
"""

from machine import ADC
import config

adc = ADC(0)

# Last good brightness, used when the ADC glitches.
_last_value = 0.25

# Rolling history of raw ADC readings (~10 s at 10 Hz).
HISTORY_SIZE = 100
_history = [0] * HISTORY_SIZE
_history_pos = 0
_history_len = 0


def read_raw_uv():
    """Raw ADC reading in microvolts."""
    return adc.read_uv()


def _interp(uv, dark_uv, bright_uv, dark_value, bright_value):
    """Linear interpolation, agnostic to which calibration point is higher."""
    if dark_uv == bright_uv:
        return bright_value

    low = dark_uv if dark_uv <= bright_uv else bright_uv
    high = bright_uv if dark_uv <= bright_uv else dark_uv
    if uv < low:
        uv = low
    elif uv > high:
        uv = high

    t = (uv - dark_uv) / (bright_uv - dark_uv)
    return dark_value + t * (bright_value - dark_value)


def read_brightness():
    """Return the brightness (0.0 - 1.0) that the display should use."""
    global _last_value
    cfg = config.get()

    if cfg.get("brightness_mode", "auto") == "manual":
        value = float(cfg.get("brightness_manual", 0.5))
    else:
        try:
            uv = adc.read_uv()
            value = _interp(
                uv,
                cfg.get("ldr_dark_uv", 3170000),
                cfg.get("ldr_bright_uv", 650000),
                float(cfg.get("brightness_min", 0.25)),
                float(cfg.get("brightness_max", 0.66)),
            )
            _last_value = value
        except OSError:
            value = _last_value

    limit = float(cfg.get("brightness_limit", 1.0))
    if value > limit:
        value = limit
    if value < 0.0:
        value = 0.0
    return value


def sample():
    """Record one sensor reading into the rolling history."""
    global _history_pos, _history_len
    try:
        uv = adc.read_uv()
    except OSError:
        return
    _history[_history_pos] = uv
    _history_pos = (_history_pos + 1) % HISTORY_SIZE
    if _history_len < HISTORY_SIZE:
        _history_len += 1


def history():
    """Return the recorded readings, oldest first."""
    if _history_len < HISTORY_SIZE:
        return list(_history[:_history_len])
    return list(_history[_history_pos:]) + list(_history[:_history_pos])


def clear_history():
    """Drop the recorded history (called when the scope starts watching)."""
    global _history_pos, _history_len
    _history_pos = 0
    _history_len = 0
