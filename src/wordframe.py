import time

LETTERS = """
ESAISTHZEHNU
FÜNFDVIERTEL
EFZWANZIGGHI
MINUTENJNACH
OGVORYHALBKM
ZWÖLFMSIEBEN
QZNEUNJEINSK
EDREILFÜNFTM
AZZWEIHVIERZ
SECHSEACHTHC
ELFVZEHNOUHR
""".strip().replace("\n", "")

#print(LETTERS)

INDICES = []
for row in reversed(range(0,11)):
    rowrange = range(0,12)
    if row % 2 == 0:
        rowrange = reversed(range(0,12))
    rowrange = map(lambda x: x + (row * 12), rowrange)
    #print(row, list(rowrange))
    INDICES.extend(rowrange)

#print(INDICES)

WORDS = { #words in the matrix as start, len
    "ES": (0, 2),
    "IST": (3,3),
    "ZEHN": (7,4),
    "FÜNF": (12,4),
    "VIERTEL": (12 + 5, 7),
    "ZWANZIG": (24 + 2, 7),
    "MINUTEN": (36, 7),
    "NACH": (36 + 7 + 1, 4),
    "VOR": (48 + 2, 3),
    "HALB": (48 + 5 + 1, 4),
    "ZWÖLF": (12 *5, 5),
    "SIEBEN": (12*5 + 6, 6),
    "NEUN": (12 * 6 + 2, 4),
    "EINS": (12 * 6 + 7, 4),
    "DREI": (12 * 7 + 1, 4),
    "hFÜNF": (12 * 7 + 6, 4),
    "ZWEI": (12 * 8 + 2, 4),
    "VIER": (12 * 8 + 7, 4),
    "SECHS": (12 * 9 , 5),
    "ACHT": (12 * 9 + 6, 4),
    "ELF": (12 * 10, 3),
    "hZEHN": (12 * 10 + 4, 4),
    "UHR": (12 * 10 + 4 + 5,3)
}

def print_word(word):
    entry = WORDS[word]
    start = entry[0]
    length = entry[1]
    actual_letters = LETTERS.replace("\n", "")
    return actual_letters[start: start + length]


#for word in WORDS:
    #print(f"{word}:\"{print_word(word)}\"")


def encode_time(hours, minutes):
    words = ["ES", "IST"]
    hourmap = ["ZWÖLF", "EINS", "ZWEI", "DREI", "VIER", "hFÜNF", "SECHS", "SIEBEN", "ACHT", "NEUN", "hZEHN", "ELF", ]
    # select matching hour
    hours = hours % 12
    
    # go back to earliest 5min interval
    while minutes % 5 != 0:
        minutes -= 1
    if minutes == 0:
        words.append(hourmap[hours])
        words.append("UHR")
    elif minutes == 30:
        words.append("HALB")
        words.append(hourmap[(hours + 1) % 12])
    elif minutes == 15:
        words.append("VIERTEL")
        words.append("NACH")
        words.append(hourmap[hours])
    elif minutes == 45:
        words.append("VIERTEL")
        words.append("VOR")
        words.append(hourmap[(hours + 1) % 12])
    else:
        minutemap = {
            5: "FÜNF",
            10: "ZEHN",
            20: "ZWANZIG"
        }

        if minutes < 25:
            words.append(minutemap[minutes])
            words.append("MINUTEN")
            words.append("NACH")
            words.append(hourmap[hours])
        elif minutes == 25:
            words.append("FÜNF")
            words.append("MINUTEN")
            words.append("VOR")
            words.append("HALB")
            words.append(hourmap[(hours + 1) % 12])
        elif minutes == 35:
            words.append("FÜNF")
            words.append("MINUTEN")
            words.append("NACH")
            words.append("HALB")
            words.append(hourmap[(hours + 1) % 12])
        else:
            diff = 60 - minutes
            words.append(minutemap[diff])
            words.append("MINUTEN")
            words.append("VOR")
            words.append(hourmap[(hours + 1) % 12])

    return words

#print(encode_time(12, 0))
#print(encode_time(16, 0))
#print(encode_time(22, 6))
#print(encode_time(3, 27))
#print(encode_time(16, 35))
#print(encode_time(16, 41))


import time
from localtime import get_local_time

def getcolor(hour, minute, second, word, count):
    return (255, 255, 255)

def write_time_to_clock(neopixel, getcolor=getcolor):
    (year, month, mday, hour, minute, second, weekday, yearday) = get_local_time()
    print("Write time:", hour, ":", minute)
    #print("localtime=", (year, month, mday, hour, minute, second, weekday, yearday))
    words = encode_time(hour, minute)
    #print(words)
    for i in range(12 * 11):
        neopixel[i] = (0,0,0)
    for word_i, word in enumerate(words):
        entry = WORDS[word]
        for i in range(entry[0], entry[0] + entry[1]):
            idx = INDICES[i]
            neopixel[idx] = getcolor(hour, minute, second, word_i, len(words))


#neopixel = [(0,0,0) * (12 * 11)]
#write_time_to_clock(neopixel)

def encode_string(str):
    start = 0
    letter_indicies = []
    for c in str:
        if c in LETTERS[start:]:
            next = LETTERS[start:].index(c) + start
            start = next + 1
            letter_indicies.append(next)
        else:
            break
    return list(map(lambda x: INDICES[x], letter_indicies))


