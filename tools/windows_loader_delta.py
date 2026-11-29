"""Reconstruct a verified loader from locally extracted stock firmware."""

from base64 import b64decode, b64encode
import binascii
from hashlib import sha256

from z7_extensions.container import extract_eg


def check_loader(loader, expected):
    if sha256(loader).hexdigest() != expected or binascii.crc_hqx(loader, 0):
        raise ValueError("The loader did not pass SHA-256 and CRC verification.")


def make_delta(stock, loader, expected):
    check_loader(loader, expected)
    if len(loader) < len(stock):
        raise ValueError("The loader is shorter than the stock EG.")
    edits = []
    for start in range(0, len(stock), 4096):
        original = stock[start:start + 4096]
        modified = loader[start:start + len(original)]
        if original == modified:
            continue
        # Store only modified bytes and their offsets.
        index = 0
        while index < len(original):
            if original[index] == modified[index]:
                index += 1
                continue
            first = index
            while index < len(original) and original[index] != modified[index]:
                index += 1
            edits.append((start + first, b64encode(modified[first:index]).decode("ascii")))
    return {"sha256": expected, "edits": edits, "tail": b64encode(loader[len(stock):]).decode("ascii")}


def apply_delta(container, delta):
    loader = bytearray(extract_eg(container))
    previous_end = 0
    for offset, encoded in delta["edits"]:
        data = b64decode(encoded, validate=True)
        stop = offset + len(data)
        if not data or offset < previous_end or stop > len(loader):
            raise ValueError("Invalid loader patch offset or length.")
        loader[offset:stop] = data
        previous_end = stop
    loader.extend(b64decode(delta["tail"], validate=True))
    expected = delta["sha256"]
    check_loader(loader, expected)
    return expected, loader
