"""Exercise the opt-in recorder through the built ARM dispatchers and file ABI."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import unittest
import zlib

from z7_extensions import card_loader
from z7_extensions.card_plan import HEADER as MODULE_HEADER, MODULE
from z7_extensions.card_relocation import AF_ABI, AF_STATE_BYTES
from z7_extensions.features.jpeg_trace_z7 import HEADER, SITES
from z7_extensions.platform.z7_380 import BASE
import test_card_load


@unittest.skipUnless(os.environ.get("Z7_CARD_BUILD"), "requires a local ARM build")
class JpegTraceTests(unittest.TestCase):
    run_load = test_card_load.CardLoadTests.run_load

    @classmethod
    def setUpClass(cls):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn import arm_const as arm

        directory = Path(os.environ["Z7_CARD_BUILD"])
        cls.report = json.loads((directory / "build.json").read_text())
        if "jpeg_trace" not in cls.report["features"]:
            raise unittest.SkipTest("requires a --jpeg-trace build")
        cls.main = (directory / "loader.main.bin").read_bytes()
        cls.app = (directory / "Z7APP.BIN").read_bytes()
        cls.blank = (directory / "Z7JPG.LOG").read_bytes()
        decoder = Path(__file__).parents[1] / "tools/decode_jpeg_trace.py"
        spec = importlib.util.spec_from_file_location("decode_jpeg_trace", decoder)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cls.decode = staticmethod(module.decode)
        cls.arm, cls.hook = arm, UC_HOOK_CODE
        cls.create_cpu = staticmethod(lambda: Uc(UC_ARCH_ARM, UC_MODE_THUMB))

    def setUp(self):
        self.delta = 0
        if self.report["abi"] >= 6:
            self.assertEqual(self.run_load(self.app, allocation=0xA44F0120)[0], card_loader.ACTIVE)
            self.cpu = cpu = self.loader_cpu
            self.delta = self.relocated_image[0] - MODULE
            self.assertNotEqual(self.delta, 0)
        else:
            self.cpu = cpu = self.create_cpu()
            cpu.mem_map(BASE, 0x2000000)
            cpu.mem_write(BASE, self.main)
            cpu.mem_map(MODULE, 0x9000)
            cpu.mem_write(MODULE, self.app)
            cpu.mem_map(card_loader.STATE & ~4095, 4096)
            self.word(card_loader.STATE, card_loader.ACTIVE)
        cpu.mem_map(0xa2100000, 0x4000)
        self.data, self.sp = 0xa2100100, 0xa2103000
        self.file = bytearray(self.blank)
        self.offset = self.open_count = 0
        self.short_write = False

        for address in (0x102d8566, 0x102d86d8, 0x102d86e6, 0x1027c048, 0x102d85f2):
            if self.delta:
                cpu.hook_del(self.loader_native_hooks[address])
            cpu.hook_add(self.hook, self.file_operation, begin=address, end=address)
        self.export_entry = self.find_export_dispatch()

    def word(self, address, value=None):
        if value is None:
            return struct.unpack("<I", self.cpu.mem_read(address, 4))[0]
        self.cpu.mem_write(address, struct.pack("<I", value))

    def regs(self, *indices):
        return [getattr(self.arm, f"UC_ARM_REG_R{index}") for index in indices]

    def invoke(self, start, stop, args=(), *, lr=0x100ae001):
        cpsr = self.arm.UC_ARM_REG_CPSR
        self.cpu.reg_write(cpsr, 0xa0000033)
        for reg, value in zip(self.regs(*range(13)), (*args, *([0] * (13 - len(args))))):
            self.cpu.reg_write(reg, value)
        self.cpu.reg_write(self.arm.UC_ARM_REG_SP, self.sp)
        self.cpu.reg_write(self.arm.UC_ARM_REG_LR, lr)
        self.cpu.emu_start(start | 1, stop, count=500_000)
        self.assertEqual(self.cpu.reg_read(self.arm.UC_ARM_REG_PC), stop)
        return [self.cpu.reg_read(x) for x in (*self.regs(*range(13)), cpsr,
                                                self.arm.UC_ARM_REG_SP, self.arm.UC_ARM_REG_LR)]

    def find_export_dispatch(self):
        entries = self.report["loader_functions"]
        site = int(self.report["features"]["jpeg_trace"]["export_callback"], 16)
        if self.delta:
            return self.word(site + self.delta) & ~1
        self.assertIn(f"dispatch_{site:08x}", entries)
        return struct.unpack_from("<I", self.main, site - BASE)[0] & ~1

    def file_operation(self, cpu, pc, _, _data):
        r0, r1, r2, r3 = [cpu.reg_read(r) for r in self.regs(0, 1, 2, 3)]
        result = card_loader.SUCCESS
        if pc == 0x102d8566:
            self.open_count += 1
            self.offset = 0
            self.assertEqual(cpu.mem_read(self.word(r0), 13), b"A:\\Z7JPG.LOG\0")
            self.assertEqual((r1, r2), (2, 0))
            self.word(r0 + 8, 17)
        elif pc == 0x102d86d8:
            data = self.file[self.offset:self.offset + r2]
            cpu.mem_write(r1, bytes(data))
            self.offset += len(data)
            self.word(r3, len(data))
        elif pc == 0x102d86e6:
            self.offset = r1
            self.word(r3, r1)
            result = 1
        elif pc == 0x1027c048:
            self.assertEqual(r0, 17)
            size = r2 // 2 if self.short_write else r2
            self.file[self.offset:self.offset + size] = cpu.mem_read(r1, size)
            self.offset += size
            self.word(r3, size)
            result = 0
        cpu.reg_write(self.regs(0)[0], result)
        cpu.reg_write(self.arm.UC_ARM_REG_PC, cpu.reg_read(self.arm.UC_ARM_REG_LR))

    def export(self):
        grid = int(self.report["features"]["grid"]["functions"]["enter"], 16) + self.delta
        self.invoke(self.export_entry, grid)

    def submit(self, site=0x100b0b12):
        job, source, output = self.data, self.data + 0x100, self.data + 0x200
        self.word(job, source)
        self.word(job + 4, output)
        self.word(source, 1 | 8256 << 16)
        self.word(source + 0x14, 0x50000100)
        self.word(source + 0x18, 0x55000200)
        self.word(output + 8, 0x58000300)
        self.cpu.mem_write(source + 0xa, struct.pack("<2H", 8256, 5504))
        return self.invoke(SITES[0][0], SITES[0][0] + 10, (job, 3, 4, 5, 0xa2000800), lr=site + 5)

    def events(self):
        header = HEADER.unpack_from(self.file)
        payload = self.file[HEADER.size:HEADER.size + header[4] * 64]
        self.assertEqual(zlib.crc32(payload), header[6])
        return list(struct.iter_unpack("<16I", payload)), header[5]

    def test_live_dispatch_and_card_export(self):
        self.submit(0x100b0010)
        self.export()
        self.assertEqual(self.open_count, 0)
        self.submit()
        prepared = self.data + 0x300
        for offset, value in ((0x14, 0x50000100), (0x18, 0x55000200), (0x1c, 0x58000300),
                              (0x40, 1), (0x48, 123456), (0xd8, self.data + 0x200), (0xdc, 1)):
            self.word(prepared + offset, value)
        self.invoke(SITES[1][0], SITES[1][0] + 10, (0, prepared))
        # Exercise the alternate zero-output-descriptor lane.
        self.word(prepared + 0xd8, 0)
        self.invoke(SITES[1][0], SITES[1][0] + 10, (0, prepared))
        notification = self.invoke(SITES[2][0], 0x1027f8cc, tuple(range(11)))
        self.assertEqual(notification[0], 0x041e0002)
        self.assertEqual(self.open_count, 0)
        self.short_write = True
        self.export()
        self.assertEqual(HEADER.unpack_from(self.file)[4], 0)
        self.short_write = False
        self.export()
        rows, drops = self.events()
        self.assertEqual([row[0] for row in rows], [1, 2, 2, 3])
        self.assertEqual(rows[0][1], 0x100b0b12)
        self.assertEqual(rows[0][10], 8256 | (5504 << 16))
        self.assertEqual((rows[1][4], rows[1][9], rows[1][13]), (1, 123456, 1))
        self.assertEqual((rows[2][4], rows[2][13]), (2, 1))
        self.assertEqual(rows[3][3], 10)
        self.assertEqual(drops, 0)
        decoded = self.decode(self.file)
        self.assertEqual(decoded["events"][0]["width"], 8256)
        self.assertEqual(decoded["events"][2]["link_basis"], "input_planes")
        self.assertEqual(decoded["events"][3]["record_kind"], 10)
        self.export()
        self.assertEqual(self.open_count, 2)
        self.file[HEADER.size] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC mismatch"):
            self.decode(self.file)

    def test_stock_fallback_and_bounded_log(self):
        self.word(card_loader.STATE, card_loader.READY)
        stock = self.submit()
        self.word(card_loader.STATE, card_loader.ACTIVE)
        self.assertEqual(self.submit(), stock)
        for _ in range(64):
            self.submit()
        self.file += b"x"
        self.export()
        self.assertEqual(self.file[:-1], self.blank)
        self.file.pop()
        self.export()
        rows, drops = self.events()
        self.assertEqual(len(rows), 64)
        self.assertEqual(drops, 1)

    def test_native_write_results_link_to_codec_range(self):
        if HEADER.unpack_from(self.blank)[1] < 2:
            self.skipTest("requires the v2 writer trace")
        self.submit()
        prepared = self.data + 0x300
        self.word(prepared + 0x1c, 0x58000300)
        self.word(prepared + 0x40, 1)
        self.word(prepared + 0x48, 0x600)
        self.word(prepared + 0xd8, self.data + 0x200)
        self.word(prepared + 0xdc, 1)
        self.invoke(SITES[1][0], SITES[1][0] + 10, (0, prepared))

        dcf, obj = (100 << 19) | (12 << 4), self.data + 0x500
        self.word(self.sp, 0x300)
        self.word(self.sp + 4, obj)
        self.word(self.sp + 8, dcf)
        self.word(obj + 0x10, 0x410)
        args = (card_loader.SUCCESS, *([0] * 8), 0x400, 0x58000200, card_loader.SUCCESS)
        self.word(card_loader.STATE, card_loader.READY)
        stock = self.invoke(SITES[3][0], 0x1026fd34, args)
        self.word(card_loader.STATE, card_loader.ACTIVE)
        self.assertEqual(self.invoke(SITES[3][0], 0x1026fd34, args), stock)

        # The direct writer uses a file handle instead of an object. A failed
        # call must not treat the previous actual-count word as valid.
        self.word(self.sp + 4, 17)
        self.word(self.sp + 8, dcf | 3)
        direct = (0, 0, 0, 0, 0x300, 0, 0, 0, 0, 0x58000700)
        self.invoke(SITES[4][0], 0x1026fde2, direct)
        self.invoke(SITES[4][0], 0x1026fdde, (5, *direct[1:]))
        self.word(self.sp + 8, dcf | 2)
        self.invoke(SITES[4][0], 0x1026fde2, direct)
        self.export()

        events = self.decode(self.file)["events"]
        self.assertEqual([row["event"] for row in events], ["submit", "codec_result"] + ["file_write"] * 3)
        self.assertEqual(events[2]["record_id"], hex(dcf))
        self.assertEqual(events[2]["file_position_after"], 0x410)
        self.assertEqual(events[2]["actual_bytes"], 0x300)
        self.assertEqual(events[2]["codec_overlaps"], [dict(codec_sequence=2, submit_sequence=1, bytes=0x200)])
        self.assertEqual(events[3]["codec_overlaps"], [dict(codec_sequence=2, submit_sequence=1, bytes=0x200)])
        self.assertIsNone(events[3]["file_position_after"])
        self.assertEqual(events[4]["actual_bytes"], 0)
        self.assertEqual(events[4]["codec_overlaps"], [])

        legacy = bytearray(self.blank)
        struct.pack_into("<I", legacy, 4, 1)
        self.assertEqual(self.decode(legacy)["version"], 1)

    def test_area_observation_preserves_native_submission(self):
        features = self.report["features"]
        if "xpan_native" not in features:
            self.skipTest("requires --xpan-observe")
        self.cpu.mem_map(0xa24e1000, 0x3000)
        self.cpu.mem_map(0xa201d000, 0x1000)
        self.word(0xa1815cdc, 9)
        self.word(0xa24e325c, 1)
        self.word(0xa24e3270, 1)
        self.word(0xa24e3274, 1)
        self.word(0xa181c764, 1)
        self.word(0xa1821394, 1)
        self.word(0xa24e3044, 1)
        self.word(int(features["xpan_native"]["preference"], 16) + self.delta, 3)
        enabled = int(features["xpan"]["menu"]["preference"], 16) + self.delta
        frame, driver, geom = self.data, self.data + 0x300, self.data + 0x400
        self.word(frame, 4)
        self.word(frame+0xe8, 0xdc55a800)
        self.word(frame+0xec, 0xdc687c00)
        self.word(driver+32, geom)
        self.word(geom+0x23c, 1024 | 704 << 16)
        self.word(geom+0x240, 2 | 4 << 16)
        self.word(geom+0x244, 1024 | 682 << 16)
        self.word(driver+4, 0x4000)
        job, ctx = self.data+0x800, self.data+0x900
        self.word(ctx+0x170, 1)
        self.word(job+0x1c, 8256 << 16)
        self.word(job+0x20, 3600 | 8256 << 16)
        self.word(job+0x24, 3600 | 16 << 16)
        self.word(job+0x28, 960)
        self.word(job+0x38, 1424)
        self.word(job+0x3c, 5408 | 3600 << 16)
        before = bytes(self.cpu.mem_read(frame, 0xb00))
        extended = "still_entry" in features["jpeg_trace"]["sites"]
        for enable in (0, 1):
            self.word(enabled, enable)
            if extended:
                entry = self.invoke(0x10124458, 0x10124460, (job, ctx, 1), lr=0x10124c1b)
                secondary = self.invoke(0x10124c5a, 0x10124c66, (job, ctx))
                if not enable:
                    stock_entry = entry, secondary
                else:
                    self.assertEqual((entry, secondary), stock_entry)
            for _ in range(2):
                preview = self.invoke(0x1023b83a, 0x1023b846, (4098, 0, 0, 0, driver, 2050, frame))
                plane = self.invoke(0x10241698, 0x102416a2, (driver, 0, 0, 0xdc55b802), lr=0x1023b84b)
                still = self.invoke(0x10124a3e, 0x10124a48, (0, 0, 0, 0, job, ctx))
                if not enable:
                    stock = preview, plane, still
                else:
                    self.assertEqual((preview, plane, still), stock)
        self.assertEqual(bytes(self.cpu.mem_read(frame, 0xb00)), before)
        self.assertEqual(self.open_count, 0)
        self.export()
        events = self.decode(self.file)["events"]
        expected = ["preview", "plane", "still", "still"]
        if extended:
            expected = ["shot_entry", "shot_entry", "preview", "preview_state", *expected[1:]]
            self.assertEqual(events[0]["caller"], "0x10124c16")
            self.assertEqual(events[0]["argument"], 1)
            self.assertEqual([events[0][k] for k in ("quality", "nef_size", "nef_compression", "nef_bit_depth")],
                             [1, 0, 1, 1])
            self.assertEqual(events[1]["site"], "0x10124c5a")
            self.assertEqual(events[3]["mode"], 9)
            self.assertEqual(events[3]["route"], "0x1")
        self.assertEqual([e["event"] for e in events], expected)
        preview, plane, still = (next(e for e in events if e["event"] == name)
                                 for name in ("preview", "plane", "still"))
        self.assertEqual(preview["y_offset"], 4098)
        self.assertEqual(preview["uv_offset"], 2050)
        self.assertEqual(plane["caller"], "0x1023b846")
        self.assertEqual(still["crop"], [5408, 3600])

    def test_abi7_rejects_payload_overlap_with_valid_digest(self):
        if self.report["abi"] != AF_ABI:
            self.skipTest("requires the ABI 7 diagnostic loader")
        end = MODULE_HEADER + struct.unpack_from("<I", self.app, 8)[0]
        image = bytearray(self.app[:end])
        # Make the executable prefix overlap display state while keeping the
        # complete file below the diagnostic staging limit.
        display_state = self.report['cached_image_limit'] - AF_STATE_BYTES
        image.extend(bytes(display_state + 4 - end))
        struct.pack_into("<I", image, 8, len(image) - MODULE_HEADER)
        struct.pack_into("<I", image, 52, 0)
        self.assertLess(len(image) + 32, self.report["card_file_limit"])
        state, _, _, calls = self.run_load(bytes(image) + hashlib.sha256(image).digest())
        self.assertEqual(state, card_loader.READY)
        self.assertNotIn("allocate", calls)
