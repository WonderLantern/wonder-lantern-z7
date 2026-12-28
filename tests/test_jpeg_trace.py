"""Exercise the opt-in recorder through the built ARM dispatchers and file ABI."""

import json
import importlib.util
import os
from pathlib import Path
import struct
import unittest
import zlib

from z7_extensions import card_loader
from z7_extensions.card_plan import MODULE
from z7_extensions.features.jpeg_trace_z7 import HEADER, SITES
from z7_extensions.platform.z7_380 import BASE


@unittest.skipUnless(os.environ.get("Z7_CARD_BUILD"), "requires a local ARM build")
class JpegTraceTests(unittest.TestCase):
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
        self.cpu = cpu = self.create_cpu()
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(MODULE, 0x9000)
        cpu.mem_write(MODULE, self.app)
        cpu.mem_map(card_loader.STATE & ~4095, 4096)
        cpu.mem_map(0xa2000000, 0x4000)
        self.data, self.sp = 0xa2000100, 0xa2003000
        self.word(card_loader.STATE, card_loader.ACTIVE)
        self.file = bytearray(self.blank)
        self.offset = self.open_count = 0
        self.short_write = False

        for address in (0x102d8566, 0x102d86d8, 0x102d86e6, 0x1027c048, 0x102d85f2):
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
        grid = int(self.report["features"]["grid"]["functions"]["enter"], 16)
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
