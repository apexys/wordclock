
from wordframe import encode_string
from colors import random_color
from neopixelsetup import np, clear_np
import time

def make_wifi_lights(iter=0):
    idcs = encode_string("WIFI")
    for i in idcs:
        np[i] = random_color(i + iter)
    np.write()


# Setup WIFI
make_wifi_lights(0)
import network
from wificredentials import WIFI_SSID, WIFI_PASS #both should be just string variables
wlan = network.WLAN()       # create station interface (the default, see below for an access point interface)
wlan.active(True)           # activate the interface
make_wifi_lights(1)
wlan.scan()                 # scan for access points
make_wifi_lights(2)
wlan.connect(WIFI_SSID, WIFI_PASS) # connect to an AP
iter = 3
while not wlan.isconnected():          # check if the station is connected to an AP
    time.sleep(0.5)
    make_wifi_lights(iter)
    iter += 1

print("WIFI MAC:", wlan.config('mac'))         # get the interface's MAC address
print("WIFI IP:", wlan.ipconfig('addr4'))      # get the interface's IPv4 addresses
clear_np()