"""Append missing native Chinese outlines to the stock Z7 format-6 font."""

import struct

FONT_POINTER = 0x1090A0A4
FONT_SIZE = 0x1090A104
STOCK_FONT = 0x106E4AEB
STOCK_SIZE = 0x49C5E

# Noto Sans CJK SC Regular 2.004 outlines converted to Nikon font units
# by the WonderLantern Z30 project. See licenses/OFL-Noto-CJK.txt.
OUTLINES = {
    '展': bytes.fromhex(
        "120004007707f8063c002f063cfcb1005300383c40c9ffff9f4ce909ff3f2404380000c5804080408040804080408040"
        "80408040804080408040c340c240c00040c201408040c241c2008040800080408000408040c083c482c07f0237fff81c"
        "d950ef151d10484a0045004b011eff0000870070010000d600cafe0000830036010000be008e00000042ff9d010000be"
        "009200000042ff5b0100007dffa5fe00002affad01000079ff47fd0021c3529332d14e2daa00733a2f75aeb8c94fff94"
        "b0d5bd0075ff1001c9e7e9cbb7f1e1d3fd8d0029ffde01e4fe00005dfebc0162fce4fcb402ea3effce16ffc785dec8ed"
        "f2f64101c603002aff9d010000d6005bfcab020030ffcf040000d00097fa85000306000024fe97fa000083007dffefce"
        "fecfc1fe9fd4feb081ea12a931e40d4e785a1a012d26010d1c01007b"
    ),
    '扩': bytes.fromhex(
        "12000200540760074e008f064efc51003e0022ff2749cf9f1f120e28000040804080408040804080cd804080c040c080"
        "4080400040c080c140804080c082c482c08040c08061018f069600000065fee00000006fff20ff00006bfed20042156f"
        "ff19ffb600c4fd00c1e2b8d7eedbeb80f4a002fd1de656ef2042fe6d00120223000025000b0216ffb5d79b003a108b00"
        "274e1600c2010cff00009100f400008203640188002d29c05065ff15c9c0e7e90100006dff57fc000092fe008aeceafe"
        "c6e2fe93f0fea690eb16b235e30d576a64f9003206010efd00006e00ff01000200eb3aba8b00"
    ),
    '鸟': bytes.fromhex(
        "12000300fd0656076300990663fc47005000090d63fc4492244f2449e2991f0000c141c2410040804000c381d1814080"
        "40c282c440c440c482408040c240c2a0028604545c46e1a000b29200b330dfa798d32170ff5162ff547bfdf6fc6d0500"
        "0077ff93fa00ac05fb0474000000fdd3feeff255ffe125ffdb88e5e3eae7caecd9fce4fc9900c402fe21ec4def1d36fa"
        "5afe150014001d060a0c171725a30012b00028fc000097fd5205000000fecdfeefeefffed7bffed054ffdedde3e0bae7"
        "d1fcd7fe70ff00b004fe1fe750ef1c51f88900fe1f001b0023080e0e19192987002101010ecd00bafa00008103c60100"
        "17332b6e0e2bb100e8ebd3cda2e7d7"
    ),
    '识': bytes.fromhex(
        "120006002b07210763005c0663fc84003b000307111b25ff634c32c6131207210000804080004080400040c081c040c0"
        "8100408000c401c800408000c24000c980401a046d05009dfd6f0200006302f9fc9300a503000077fc5bfc00660208ff"
        "8c00333aa97135ff5842ff17b768ffc2e94aaac40097ce00f4fd87009e00decd52ff51ffc9fe9994ec12a938e40e6662"
        "9f001e01e6fced04655c3ad57b946f9521d59596df2b936e87735eff3efeb7010000aefcd800a4000ae123b20fea7aff"
        "985aff7fffa5b4d5d9f4f0f117c541eb101511353f2958003500c502dffe00"
    ),
}


def install(plan):
    blob = plan.image.read(STOCK_FONT, STOCK_SIZE)
    if blob[:8] != b"hif\x01\x00\x02\x06\x00":
        raise ValueError("Unexpected Z7 Chinese font header")
    index, data = struct.unpack_from("<II", blob, 0x2C)
    features, = struct.unpack_from("<I", blob, 0x3C)
    sections, directory_size = struct.unpack_from("<HI", blob, 0x40)
    primary = 0x40 + directory_size
    count, = struct.unpack_from("<H", blob, primary)
    map_end = primary + 2 + count * 6
    entries = list(struct.iter_unpack("<3H", blob[primary + 2:map_end]))
    # The alternate character maps also reserve IDs whose original outlines
    # are absent from this camera. Allocate above all of those mappings.
    next_id = max(glyph + run for _, glyph, run in entries)
    for i in range(sections - 1):
        offset, = struct.unpack_from("<I", blob, 0x47 + 5 * i)
        start = 0x40 + offset
        count, = struct.unpack_from("<H", blob, start)
        end = start + 2 + count * 6
        if not map_end <= start < end <= index:
            raise ValueError("Unexpected alternate font character map")
        for _, glyph, run in struct.iter_unpack("<3H", blob[start + 2:end]):
            next_id = max(next_id, glyph + run)
    ranges, = struct.unpack_from("<H", blob, index)
    cursor = index + 2
    for _ in range(ranges):
        first, _, span = struct.unpack_from("<HIH", blob, cursor)
        next_id = max(next_id, first + span)
        cursor += 8 + span * 2
    if cursor != features or not map_end <= index < features < data:
        raise ValueError("Unexpected Z7 Chinese font section layout")

    records = bytearray()
    offsets = []
    for char in sorted(OUTLINES):
        cp = ord(char)
        if any(first <= cp < first + run for first, _, run in entries):
            raise ValueError(f"Z7 Chinese font already maps {char}")
        entries.append((cp, next_id + len(offsets), 1))
        offsets.append(len(records))
        records.extend(OUTLINES[char])
    cmap = struct.pack("<H", len(entries)) + b"".join(struct.pack("<3H", *entry) for entry in sorted(entries))
    extra_range = struct.pack("<HIH", next_id, len(blob) - data, len(offsets))
    extra_range += struct.pack(f"<{len(offsets)}H", *offsets)
    map_growth = len(cmap) - (map_end - primary)
    index_growth = len(extra_range)
    header = bytearray(blob[:primary])
    struct.pack_into("<II", header, 0x2C, index + map_growth, data + map_growth + index_growth)
    struct.pack_into("<I", header, 0x3C, features + map_growth + index_growth)
    for i in range(sections - 1):
        offset_pos = 0x47 + i * 5
        old, = struct.unpack_from("<I", header, offset_pos)
        struct.pack_into("<I", header, offset_pos, old + map_growth)
    font = (bytes(header) + cmap + blob[map_end:index] + struct.pack("<H", ranges + 1)
            + blob[index + 2:features] + extra_range + blob[features:] + records)
    for target, value, original in (
        (FONT_POINTER, plan.alloc(font), STOCK_FONT), (FONT_SIZE, len(font), STOCK_SIZE),
    ):
        plan.edit(target, struct.pack("<I", value), "Extend native Simplified Chinese font",
                  struct.pack("<I", original))
