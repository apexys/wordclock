"""Little LED indicators shown on the matrix.

The "WIFI" letters are used as a connection indicator: they cycle while
joining a network, go green on success / red on failure, and are shown
(cycling) whenever the time has not been synchronised yet, so the user can
tell the displayed time is not trustworthy.
"""

from neopixelsetup import np
from matrix import encode_string
from colors import hsl_to_rgb

_WIFI = encode_string("WIFI")


def _fill(color):
    for i in _WIFI:
        np[i] = color
    np.write()


def wifi_waiting(step=0):
    """Cycle colours through the WIFI letters. ``step`` advances the animation."""
    lightness = 0.55
    for k, i in enumerate(_WIFI):
        np[i] = hsl_to_rgb((step * 0.05 + k * 0.12) % 1.0, 1.0, lightness)
    np.write()


def wifi_ok(step=0):
    _fill((0, 180, 0))


def wifi_fail(step=0):
    _fill((200, 0, 0))
