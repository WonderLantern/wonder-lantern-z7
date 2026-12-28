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


def decode(blob):
    if len(blob) != HEADER.size + CAPACITY * RECORD_BYTES + 8:
        raise ValueError("Wrong Z7JPG.LOG file size")
    magic, version, stride, capacity, count, dropped, crc, reserved = HEADER.unpack_from(blob)
    if (magic, version, stride, capacity, reserved) != (MAGIC, VERSION, RECORD_BYTES, CAPACITY, 0):
        raise ValueError("Unknown Z7JPG.LOG format")
    if count > capacity or struct.unpack_from("<2I", blob, len(blob) - 8) != (FOOTER, ~FOOTER & 0xffffffff):
        raise ValueError("Invalid Z7JPG.LOG count or footer")
    payload = blob[HEADER.size:HEADER.size + count * stride]
    if zlib.crc32(payload) != crc:
        raise ValueError("Snapshot CRC mismatch, possibly an incomplete export")
    events = []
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
        elif kind == 3:
            row.update(event="file_saved_notification", record_id=hex(job), slot=job >> 29,
                       group=(job >> 19) & 1023, number=(job >> 4) & 32767,
                       record_kind=job & 15, finalize_arg2=a, finalize_arg3=b)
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
