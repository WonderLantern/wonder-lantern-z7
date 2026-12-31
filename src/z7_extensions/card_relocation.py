"""Derive checked fixups for Z7APP images linked on 64 KiB boundaries."""

import struct

from .card_plan import CODE_OFFSET


ABI = 6
PROBE_BASE = 0xBA270000
MOVT = 1 << 31
DISPLAY_STATE = 0x8100
DISPLAY_STATE_BYTES = 0x1000
IMAGE_CAPACITY = DISPLAY_STATE + DISPLAY_STATE_BYTES
AF_ABI = 8
AF_SLOTS = 120  # 115 standard hooks plus optional frame-hold dispatch
AF_MAX_FILE = 0x54000
AF_JPEG_SLOTS = 124
AF_JPEG_MAX_FILE = 0x56000
AF_DISPLAY_STATE = AF_MAX_FILE
AF_STATE_BYTES = 0x2000
AF_IMAGE_CAPACITY = AF_DISPLAY_STATE + AF_STATE_BYTES


def _movt(value):
    lo, hi = struct.unpack('<HH', value)
    if lo & 0xFBF0 != 0xF2C0 or hi & 0x8000:
        return None
    immediate = (lo & 15) << 12 | (lo & 0x400) << 1 | (hi & 0x7000) >> 4 | (hi & 255)
    return immediate, lo & 0xFBF0, hi & 0x8F00


def relocation_table(image, probe, base, *, code_offset=CODE_OFFSET,
                     state=DISPLAY_STATE, capacity=IMAGE_CAPACITY):
    """Check every changed byte against a local pointer or a Thumb MOVT."""
    if len(image) != len(probe) or image[:code_offset] != probe[:code_offset]:
        raise ValueError('Changing the link address changed the Z7APP layout')
    fixups = []
    cursor = code_offset
    while cursor < len(image):
        if image[cursor] == probe[cursor]:
            cursor += 1
            continue
        candidates = []
        for offset in range(max(code_offset, cursor - 3), min(cursor, len(image) - 4) + 1):
            if offset % 2 or (fixups and offset < (fixups[-1] & ~MOVT) + 4):
                continue
            first, second = image[offset:offset+4], probe[offset:offset+4]
            a, b = int.from_bytes(first, 'little'), int.from_bytes(second, 'little')
            if (0 <= a - base < len(image) or state <= a - base < capacity) and b - PROBE_BASE == a - base:
                candidates.append(offset)
            a, b = _movt(first), _movt(second)
            if (a and b and 0 <= a[0] - (base >> 16) <= (capacity - 1) >> 16
                    and b[0] - (PROBE_BASE >> 16) == a[0] - (base >> 16) and a[1:] == b[1:]):
                candidates.append(offset | MOVT)
        if len(candidates) != 1:
            raise ValueError(f'Unrecognized or ambiguous Z7APP relocation at {cursor:#x}')
        fixups.extend(candidates)
        cursor = (fixups[-1] & ~MOVT) + 4
    return struct.pack(f'<{len(fixups)}I', *fixups)
