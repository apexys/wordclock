"""Render the time as words on the LED matrix."""

import config
from matrix import INDICES
from localtime import get_local_time

WORDS = {  # word -> (start index, length) in the logical matrix
    "ES": (0, 2),
    "IST": (3, 3),
    "ZEHN": (7, 4),
    "FÜNF": (12, 4),
    "VIERTEL": (12 + 5, 7),
    "ZWANZIG": (24 + 2, 7),
    "MINUTEN": (36, 7),
    "NACH": (36 + 7 + 1, 4),
    "VOR": (48 + 2, 3),
    "HALB": (48 + 5 + 1, 4),
    "ZWÖLF": (12 * 5, 5),
    "SIEBEN": (12 * 5 + 6, 6),
    "NEUN": (12 * 6 + 2, 4),
    "EINS": (12 * 6 + 7, 4),
    "EIN": (12 * 6 + 7, 3),
    "DREI": (12 * 7 + 1, 4),
    "hFÜNF": (12 * 7 + 6, 4),
    "ZWEI": (12 * 8 + 2, 4),
    "VIER": (12 * 8 + 7, 4),
    "SECHS": (12 * 9, 5),
    "ACHT": (12 * 9 + 6, 4),
    "ELF": (12 * 10, 3),
    "hZEHN": (12 * 10 + 4, 4),
    "UHR": (12 * 10 + 4 + 5, 3),
}


def encode_time(hours, minutes):
    """Return the list of words that spell the given time (German)."""
    words = ["ES", "IST"]
    hourmap = ["ZWÖLF", "EINS", "ZWEI", "DREI", "VIER", "hFÜNF",
               "SECHS", "SIEBEN", "ACHT", "NEUN", "hZEHN", "ELF"]
    hours = hours % 12

    # round down to the nearest 5 minutes
    while minutes % 5 != 0:
        minutes -= 1

    if minutes == 0:
        # German says "ein Uhr", not "eins Uhr".
        hour_word = "EIN" if hours == 1 else hourmap[hours]
        words += [hour_word, "UHR"]
    elif minutes == 30:
        words += ["HALB", hourmap[(hours + 1) % 12]]
    elif minutes == 15:
        words += ["VIERTEL", "NACH", hourmap[hours]]
    elif minutes == 45:
        words += ["VIERTEL", "VOR", hourmap[(hours + 1) % 12]]
    else:
        minutemap = {5: "FÜNF", 10: "ZEHN", 20: "ZWANZIG"}
        if minutes < 25:
            words += [minutemap[minutes], "MINUTEN", "NACH", hourmap[hours]]
        elif minutes == 25:
            words += ["FÜNF", "MINUTEN", "VOR", "HALB", hourmap[(hours + 1) % 12]]
        elif minutes == 35:
            words += ["FÜNF", "MINUTEN", "NACH", "HALB", hourmap[(hours + 1) % 12]]
        else:
            words += [minutemap[60 - minutes], "MINUTEN", "VOR",
                      hourmap[(hours + 1) % 12]]

    return words


def write_time_to_clock(neopixel, getcolor):
    """Light the words for the current local time. ``getcolor`` decides colour."""
    (year, month, mday, hour, minute, second, weekday, yearday) = get_local_time()
    if config.get("debug_log"):
        print("Write time:", hour, ":", minute)

    words = encode_time(hour, minute)
    for i in range(12 * 11):
        neopixel[i] = (0, 0, 0)
    for word_i, word in enumerate(words):
        start, length = WORDS[word]
        for i in range(start, start + length):
            neopixel[INDICES[i]] = getcolor(hour, minute, second, word_i, len(words))
