"""Decode the experimental Z7JPG.LOG into JSON for L/S comparisons."""

import argparse
import json
from pathlib import Path
import struct
import sys
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from z7_extensions.features.jpeg_trace_z7 import CAPACITY, FOOTER, HEADER, MAGIC, RECORD_BYTES, VERSION

RECORD = struct.Struct("<16I")


def writer_overlaps(results, address, actual):
    """Report prior successful codec ranges that intersect a written span."""
    stop = address + actual
    if not address or not actual or stop > 1 << 32:
        return []
    overlaps = []
    for row in results:
        start = int(row["destination"], 16)
        end = start + row["reported_length"]
        if not start or end > 1 << 32:
            continue
        length = min(stop, end) - max(address, start)
        if length > 0:
            overlaps.append(dict(codec_sequence=row["sequence"],
                                 submit_sequence=row["latest_matching_submit_sequence"], bytes=length))
    return overlaps


def decode(blob):
    if len(blob) != HEADER.size + CAPACITY * RECORD_BYTES + 8:
        raise ValueError("Wrong Z7JPG.LOG file size")
    magic, version, stride, capacity, count, dropped, crc, reserved = HEADER.unpack_from(blob)
    if (magic, stride, capacity, reserved) != (MAGIC, RECORD_BYTES, CAPACITY, 0) or version not in (1, VERSION):
        raise ValueError("Unknown Z7JPG.LOG format")
    if count > capacity or struct.unpack_from("<2I", blob, len(blob) - 8) != (FOOTER, ~FOOTER & 0xffffffff):
        raise ValueError("Invalid Z7JPG.LOG count or footer")
    payload = blob[HEADER.size:HEADER.size + count * stride]
    if zlib.crc32(payload) != crc:
        raise ValueError("Snapshot CRC mismatch, possibly an incomplete export")
    events, codec_results = [], []
    for seq, event in enumerate(RECORD.iter_unpack(payload), 1):
        kind, site, context, job, source, output, y, c, dst, length, geometry, strides, flags, related, a, b = event
        row = dict(sequence=seq, site=hex(site))
        if kind == 1:
            row.update(event="submit", context=hex(context), job=hex(job), input_descriptor=hex(source),
                       output_descriptor=hex(output), width=geometry & 65535, height=geometry >> 16,
                       y_stride=strides & 65535, chroma_stride=strides >> 16, format=related,
                       y=hex(y), chroma=hex(c), destination=hex(dst), output_field_0c=length,
                       job_field_0c=hex(flags), job_field_28=hex(a), job_field_2c=hex(b))
        elif kind == 2:
            row.update(event="codec_result", context=hex(context), prepared=hex(job),
                       output_descriptor=hex(output), destination=hex(dst), reported_length=length,
                       y=hex(y), chroma=hex(c), width=geometry & 65535, height=geometry >> 16,
                       link_basis="output" if source == 1 else "input_planes",
                       result_flag_40=flags, latest_matching_submit_sequence=related,
                       prepared_field_d4=hex(a), prepared_field_dc=hex(b))
            if flags and length and source == 1:
                codec_results.append(row)
        elif kind == 3:
            row.update(event="file_saved_notification", record_id=hex(job), slot=job >> 29,
                       group=(job >> 19) & 1023, number=(job >> 4) & 32767,
                       record_kind=job & 15, finalize_arg2=a, finalize_arg3=b)
        elif kind == 4 and version >= 2:
            row.update(event="file_write", record_id=hex(job), slot=job >> 29,
                       group=(job >> 19) & 1023, number=(job >> 4) & 32767,
                       record_kind=job & 15, writer="object" if site == 0x1026fd2a else "direct",
                       object_or_handle=hex(output), source_address=hex(dst), requested_bytes=a,
                       actual_bytes=length, status=hex(flags),
                       file_position_after=(strides << 32) | geometry if related else None,
                       codec_overlaps=writer_overlaps(codec_results, dst, length) if length <= a else [])
        elif kind == 5 and version >= 2:
            row.update(event="preview", profile=context, area=related, display=output,
                       frame_type=flags, frame=hex(job), driver=hex(source),
                       y=hex(y), chroma=hex(c), y_offset=dst, uv_offset=length,
                       geometry_words=[hex(v) for v in (geometry, a, strides, b)])
        elif kind == 6 and version >= 2:
            row.update(event="plane", profile=context, area=related, display=output,
                       caller=hex((job & ~1)-4), controller=hex(source),
                       controller_offset=hex(a), route=hex(flags), y=hex(y),
                       bank=length, mode=b)
        elif kind == 7 and version >= 2:
            row.update(event="still", profile=source, context=hex(context), job=hex(job),
                       area=related & 255, size_index=output, format_fields=hex(flags),
                       window=[y >> 16, c & 65535], active=[c >> 16, geometry & 65535],
                       origin=[geometry >> 16, strides & 65535],
                       inset=[a & 65535, a >> 16], crop=[b & 65535, b >> 16])
        elif kind == 8 and version >= 2:
            row.update(event="preview_state", profile=context, area=related, display=output,
                       frame=hex(job), mode=flags, route=hex(geometry), driver_index=y,
                       controller=hex(c), controller_offset=hex(dst), page_stack=hex(source),
                       page_depth=strides, inactive=a, disp_page=b)
        elif kind == 9 and version >= 2:
            row.update(event="shot_entry", profile=source, context=hex(context), job=hex(job),
                       caller=hex((output & ~1)-4), argument=y, quality=a,
                       nef_size=b & 255, nef_compression=(b >> 8) & 255, nef_bit_depth=(b >> 16) & 255,
                       area=related & 255, context_type=c, field_70=hex(dst), field_88=length,
                       field_2538=geometry, field_2811=strides,
                       format=flags & 255, size_index=(flags >> 8) & 255,
                       alternate_size=(flags >> 16) & 255)
        else:
            raise ValueError(f"Unknown record type {kind} in record {seq}")
        events.append(row)
    return dict(version=version, capacity=capacity, count=count, dropped=dropped, events=events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(decode(args.log.read_bytes()), indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
