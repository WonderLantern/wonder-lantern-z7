"""Checked assembly helpers for optional Keystone-backed target features."""
import struct


def constant(register, value):
    return f'movw {register}, #{value & 65535}; movt {register}, #{value >> 16};'


def invoke(address, thumb=True):
    return constant('r12', address | 1 if thumb else address & ~1) + ' blx r12;'


def jump(site, target, length=8):
    if site % 4 == 0:
        code = bytes.fromhex('dff800f0') + struct.pack('<I', target | 1)
    else:
        code = bytes.fromhex('dff804f0 00bf') + struct.pack('<I', target | 1)
    if length < len(code) or (length - len(code)) % 2:
        raise ValueError('Jump does not fit the displaced instruction window')
    return code + bytes.fromhex('00bf') * ((length - len(code)) // 2)


def branch_w(site, target):
    """Encode a four-byte Thumb branch to a nearby veneer."""
    distance = target - (site + 4)
    if distance % 2 or not -(1 << 24) <= distance < (1 << 24):
        raise ValueError(f'Thumb branch out of range at {site:#x}')
    sign = (distance >> 24) & 1
    j1 = 1 ^ sign ^ ((distance >> 23) & 1)
    j2 = 1 ^ sign ^ ((distance >> 22) & 1)
    return struct.pack('<2H', 0xF000 | sign << 10 | ((distance >> 12) & 0x3FF),
                       0x9000 | j1 << 13 | j2 << 11 | ((distance >> 1) & 0x7FF))


def assemble(source, address, capacity):
    try:
        from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB, KS_MODE_V8
    except ImportError as error:
        raise ValueError('Install keystone-engine to assemble Z7 Thumb code') from error
    raw, _ = Ks(KS_ARCH_ARM, KS_MODE_THUMB | KS_MODE_V8).asm(source, addr=address, as_bytes=True)
    if raw is None or len(raw) > capacity:
        raise ValueError(f'Assembled function exceeds its {capacity}-byte slot')
    return bytes(raw)
