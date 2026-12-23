"""The letter matrix: layout, physical LED indices and lookup.

Kept free of heavy imports (no network/time) so indicators can use it before
the WiFi stack is up.
"""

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

# Map logical cell index -> physical NeoPixel index (the panels alternate
# direction row by row and rows run bottom-to-top).
INDICES = []
for row in reversed(range(0, 11)):
    rowrange = range(0, 12)
    if row % 2 == 0:
        rowrange = reversed(range(0, 12))
    INDICES.extend([x + (row * 12) for x in rowrange])


def encode_string(text):
    """Find the physical LED indices spelling ``text`` (greedy, in order)."""
    start = 0
    found = []
    for char in text:
        if char in LETTERS[start:]:
            position = LETTERS[start:].index(char) + start
            start = position + 1
            found.append(position)
        else:
            break
    return [INDICES[i] for i in found]
