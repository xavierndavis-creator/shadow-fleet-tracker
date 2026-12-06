"""Is a reported position well inland? Used to drop spoofed AIS positions.

GPS jamming and spoofing (heavy around Russia since 2022) makes ships broadcast
fake positions, often the same point far inland for every ship nearby, which
would otherwise show up as tracks across land and as fake close approaches.

data/inland_mask.bin is a 0.05-degree world grid (zlib-compressed bit array,
rows from 90N southward, columns from 180W eastward). A cell is set only when it
and every cell around it are entirely land in the 1 km Global Land Mask
(github.com/toddkarin/global-land-mask, built from GLOBCOVER), so ports, berths,
estuaries and anything within a few kilometres of water are never flagged.
Rebuild it with tools/build_inland.py.
"""
import zlib
from pathlib import Path

MASK = Path(__file__).resolve().parent.parent / "data" / "inland_mask.bin"
STEP = 0.05
ROWS, COLS = 3600, 7200
_bits = None


def _load():
    global _bits
    if _bits is None:
        try:
            _bits = zlib.decompress(MASK.read_bytes())
        except (OSError, zlib.error):
            _bits = b""  # no mask: never reject
    return _bits


def inland(lat, lon):
    bits = _load()
    if not bits:
        return False
    r = min(ROWS - 1, max(0, int((90 - lat) / STEP)))
    c = min(COLS - 1, max(0, int((lon + 180) / STEP)))
    i = r * COLS + c
    return bool(bits[i >> 3] & (0x80 >> (i & 7)))
