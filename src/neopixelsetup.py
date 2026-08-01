# Setup neopixels
from machine import Pin
from neopixel import NeoPixel
import time

pin = Pin(1, Pin.OUT)   # set GPIO0 to output to drive NeoPixels
np = NeoPixel(pin, 11*12)
for i in range(11*12):
    np[i] = (255,255,255)
    np.write()
    time.sleep(0.001)
    np[i] = (0,0,0)
    np.write()


def clear_np():
    for i in range(11*12):
        np[i] = (0,0,0)
    np.write()
