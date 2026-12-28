"""Experimental C 3.80 fastest-row interval, installed by the card initializer."""
import struct

TABLE = 0xA18B6BDC
FAST_ROW = TABLE + 6 * 24
STOCK = (111, 120, 111, 120, 125, 151)
INTERVAL_MS = 80


def install(plan, ram):
    # r0 == 2 in 0x1016B554. Keep all six column selectors and other rows intact.
    before = struct.pack("<6I", *STOCK)
    if plan.image.read(FAST_ROW, len(before)) != before:
        raise ValueError("Unexpected Z7 C 3.80 burst interval row")
    if any(site < FAST_ROW + len(before) and site + len(old) > FAST_ROW
           for site, (old, _) in ram.items()):
        raise ValueError("Overlapping burst interval edit")
    ram[FAST_ROW] = before, struct.pack("<6I", *([INTERVAL_MS] * 6))
    return dict(address=hex(FAST_ROW), row=6, stock_ms=STOCK, request_ms=INTERVAL_MS,
                storage="Z7APP.BIN", camera_verified=False)
