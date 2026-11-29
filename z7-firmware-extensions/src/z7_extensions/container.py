"""Decode supported stock containers using input-derived XOR masks.

Known-zero offsets are version-specific observations, not bundled firmware
bytes or copied XOR tables. The full input hash is checked before decoding.
"""
import binascii
import json
import struct
from importlib.resources import files

from .platform.z7_380 import (StockImage, MAIN_PAYLOAD_SHA256, sha256)

# Z7 C 3.80 outer upgrade container.
Z7_CONTAINER_SHA256 = '07cf19513ada5b770caec4cfc3531a6734c48aede28dcec037f0f8374ef441a2'
Z7_CONTAINER_SIZE = 34472614
Z7_ZERO_ANCHOR = 0x3A00


def _load_samples(package, filename):
    return json.loads(files(package).joinpath(filename).read_text(encoding='utf-8'))


def recover_mask(encoded_body, samples=None, zero_anchor=None):
    """Recover the 64 KiB XOR mask from known-zero plaintext observations."""
    if samples is None:
        samples = _load_samples('z7_extensions.platform', 'z7_380_zero_samples.json')
    if zero_anchor is None:
        zero_anchor = Z7_ZERO_ANCHOR
    encoded_body = bytes(encoded_body)
    if len(encoded_body) <= max(list(samples) + [zero_anchor + 255]):
        raise ValueError('Body is too short for this version-specific decoder')
    # A known-zero 256-byte aligned span yields column mask differences.
    columns = bytes(value ^ encoded_body[zero_anchor]
                    for value in encoded_body[zero_anchor:zero_anchor + 256])
    # At known-zero offsets: encoded[i] ^ columns[i & 255] = row ^ block.
    # Normalize row[0] to zero. Samples form a spanning tree of 512 nodes.
    values = [None] * 512
    values[0] = 0
    for offset in samples:
        row = (offset >> 8) & 255
        block = 256 + ((offset >> 16) & 255)
        value = encoded_body[offset] ^ columns[offset & 255]
        if values[row] is not None:
            recovered = values[row] ^ value
            if values[block] is not None and values[block] != recovered:
                raise ValueError('Inconsistent known-zero mask samples')
            values[block] = recovered
        elif values[block] is not None:
            values[row] = values[block] ^ value
        else:
            raise ValueError('Disconnected mask sample ordering')
    if any(value is None for value in values):
        raise ValueError('Incomplete mask recovery')
    return columns, bytes(values[:256]), bytes(values[256:])


def decode_body(encoded_body, samples=None, zero_anchor=None):
    columns, rows, blocks = recover_mask(encoded_body, samples=samples, zero_anchor=zero_anchor)
    # Build 64 KiB column/row mask; the high-byte mask repeats every 16 MiB.
    pattern = b''.join(columns.translate(bytes(v ^ row for v in range(256))) for row in rows)
    body = bytearray(encoded_body)
    for start in range(0, len(body), 65536):
        high = blocks[(start >> 16) & 255]
        stop = min(start + 65536, len(body))
        low = max(start, 32)
        body[low:stop] = bytes(value ^ pattern[i - start] ^ high
                               for i, value in enumerate(encoded_body[low:stop], low))
    return bytes(body)


def extract_eg(encoded):
    """Extract the checked stock MAIN from a Nikon Z7 C 3.80 container."""
    samples = _load_samples('z7_extensions.platform', 'z7_380_zero_samples.json')
    encoded = bytes(encoded)
    if len(encoded) != Z7_CONTAINER_SIZE or sha256(encoded) != Z7_CONTAINER_SHA256:
        raise ValueError('Original Z_7_0380.bin SHA-256 mismatch; only stock Z7 C 3.80 is supported')
    body = decode_body(encoded[32:], samples=samples, zero_anchor=Z7_ZERO_ANCHOR)
    if body[:32] != b' ' * 32 or struct.unpack_from('>4I', body, 32) != (4, 176, 0, 0):
        raise ValueError('Unexpected decoded Z7 stock header')
    cursor = 176
    main = None
    names = set()
    for index in range(4):
        raw_name, start, size, reserved0, reserved1 = struct.unpack_from('>16s4I', body, 48 + index * 32)
        name = raw_name.rstrip(b'\0')
        if name in names or reserved0 or reserved1 or start != cursor or size < 2 or start + size > len(body) - 16:
            raise ValueError('Unexpected decoded Z7 module bounds')
        names.add(name)
        if name == b'eg1610_038000.bi':
            main = body[start:start + size]
        cursor += size
    if cursor != len(body) - 16 or main is None or len(main) < 2:
        raise ValueError('Missing Z7 EG module or incomplete body coverage')
    if sha256(main[:-2]) != MAIN_PAYLOAD_SHA256:
        raise ValueError('Recovered Z7 MAIN payload SHA-256 mismatch')
    # StockImage verifies the full module CRC and fingerprint before returning.
    return StockImage(main).data
