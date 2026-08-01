# This file is executed on every boot (including wake-boot from deepsleep)
#import esp
#esp.osdebug(None)
#import webrepl
#webrepl.start()
# test modification

# init LED matrix
from neopixelsetup import np
# init WIFI
import wifisetup
# init RTC
import timesetup

from wordframe import write_time_to_clock
from colors import random_color, hsl_to_rgb
from brightness import read_brightness
# def getcolor(hour, minute, second, word, count):
#     if word < 2:
#         hue = (((word * 30) + second) % 30) / 60.0  + (word * (1.0 / 60.0))
#     elif word == count -1:
#         hue = ((hour + 6) % 12) / 12.0  + (word * (1.0 / 12.0))
#     else:
#         hue = minute / 60.0 + (word * (1.0 / 60.0))
#     bright = read_brightness()
#     #print("Bright", bright, "Hue", hue, "Seed", hour, minute, second, word, count)
#     return hsl_to_rgb(hue, 1.0, bright / 2.0)

# def getcolor(hour, minute, second, word, count):
#     # Continuous hue cycle: adjust 1.5 to change speed (full wheel per minute)
#     time_phase = (second * 1.5) / 60.0

#     if word < 2:
#         # "IT IS" group: stays together, drifts smoothly
#         hue = (time_phase + word * 0.03) % 1.0
#     elif word == count - 1:
#         # Hour word: anchored to hour, but still animates
#         hour_base = ((hour % 12) / 12.0)
#         hue = (hour_base + time_phase) % 1.0
#     else:
#         # Middle words: follow minute phase, spaced by word index
#         min_base = (minute / 60.0)
#         hue = (min_base + time_phase + word * 0.04) % 1.0

#     bright = read_brightness()
#     lightness = max(0.0, min(1.0, bright / 2.0))  # Keeps your brightness scaling

#     return hsl_to_rgb(hue, 1.0, lightness)

# def getcolor(hour, minute, second, word, count):
#     """
#     Generate HSL color for a word based on its position and current time.
#     - Words 0,1 ("It is"): 1/3 hue revolution per second
#     - Last word: Hour indicator (Blue @0, Green @3, Red @6, Green @9, Blue @12)
#     - Middle words: Minute base hue, drifting with seconds, spaced by word index
#     """
#     # Brightness handling (read_brightness returns 0.0-1.0)
#     lightness = read_brightness() / 2.0  # Scales to 0.0-0.5 for safe LED brightness

#     if word < 2:
#         # "IT IS" words: 1/3 hue revolution per second
#         # Adds a tiny offset so the two words don't blend into identical colors
#         hue = (second / 3.0 + word * 0.02) % 1.0
        
#     elif word == count - 1:
#         # Last word: Hour indicator
#         # Smooth cycle: 0h=Blue(0.666) -> 3h=Green(0.333) -> 6h=Red(0.0) 
#         # -> 9h=Green(0.333) -> 12h=Blue(0.666)
#         h = hour % 12
#         if h < 6:
#             hue = (2.0/3.0 - h / 9.0) % 1.0
#         else:
#             hue = ((h - 6) / 9.0) % 1.0
            
#     else:
#         # Middle words: Minute-based hue with second drift and word spacing
#         hue = (minute / 60.0 + second / 20.0 + word * 0.04) % 1.0

#     # Saturation = 1.0 (full color), Lightness from brightness
#     return hsl_to_rgb(hue, 1.0, lightness)


def getcolor(hour, minute, second, word, count):
    # Brightness handling (read_brightness returns 0.0-1.0)
    lightness = read_brightness() / 2.0  # Scales to 0.0-0.5 for actual colors
    h = hour % 12
    h += (minute / 60.0) + (second / 3600.0)
    if h < 6:
        hue = (2.0/3.0 - h / 9.0) % 1.0
    else:
        hue = ((h - 6) / 9.0) % 1.0
    hue = (hue + word * 0.02) % 1.0
    # Saturation = 1.0 (full color), Lightness from brightness
    return hsl_to_rgb(hue, 1.0, lightness)


write_time_to_clock(np, getcolor=getcolor)
np.write()

from machine import Timer

import time
from timesetup import sync_rtc
from localtime import get_local_time
def update_time(timer):
    (year, month, mday, hour, minute, second, weekday, yearday) = get_local_time()
    if hour % 6 == 0 and minute == 0 and second == 0:
        sync_rtc()
    write_time_to_clock(np, getcolor=getcolor)
    np.write()

tim0 = Timer(0)
tim0.init(period=1000, mode=Timer.PERIODIC, callback=update_time)