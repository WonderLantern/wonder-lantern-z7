"""Run the actual C 3.80 receiver lookups and packet loop with synthetic bank data."""
import json
import os
from pathlib import Path
import struct
import unittest

import test_card_load
from z7_extensions import card_loader as loader


@unittest.skipUnless(os.environ.get("Z7_CARD_BUILD"), "set Z7_CARD_BUILD to the probe build")
class OpenGateTests(unittest.TestCase):
    run_load = test_card_load.CardLoadTests.run_load

    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["Z7_CARD_BUILD"])
        cls.report = json.loads((root / "build.json").read_text())
        cls.feature = cls.report["features"].get("open_gate_probe")
        if not cls.feature:
            raise unittest.SkipTest("requires --open-gate-probe")
        cls.main = (root / "loader.main.bin").read_bytes()
        cls.app = (root / "Z7APP.BIN").read_bytes()

    def test_native_packet_loop(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_LR

        self.assertEqual(self.run_load(self.app)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        base, image = self.relocated_image
        offset = self.feature["shadow_offset"]
        shadow = base + offset
        self.assertEqual(struct.unpack_from("<5I", image, offset), (3, 0, 0, 0, 0))
        for index, (front, scaler, rows) in enumerate(((0x11527f94, 0x11529ba8, 920),
                                                       (0x115286ec, 0x11529e8c, 1380))):
            expected = cpu.mem_read(front, 376) + cpu.mem_read(scaler, 148)
            struct.pack_into("<I", expected, 0, 1840)
            struct.pack_into("<H", expected, 376+22, 1840)
            struct.pack_into("<H", expected, 376+108, rows)
            self.assertEqual(cpu.mem_read(shadow+20+524*index, 524), expected)

        bank = 0xa97080c0
        cpu.mem_map(0xa9709000, 0xd0000)
        cpu.mem_write(0xa18fa724, struct.pack("<I", bank))
        cpu.mem_write(bank+0xbe014, b"\x04\x70")
        lengths = bank+0xc13b0
        cpu.mem_write(lengths, struct.pack("<93H", 8, 17, *([4]*90), 0))
        window = bytes.fromhex("810007020001c60114061000000a0000ff")
        stream = b"12345678" + window + bytes(range(4))*90

        def populate(mode):
            cpu.mem_write(bank+0xbf3b0+(mode-1)*0x220, stream)
            cpu.mem_write(bank+0x4a60+(2*mode-1)*64, struct.pack("<4H", 20, 16, 2760, 1556))
            cpu.mem_write(bank+0xf50+(2*mode+3)*80+18, struct.pack("<5H", 2780, 2760, 20, 146, 1556))

        def run(entry, first=0, second=0):
            cpu.reg_write(UC_ARM_REG_R0, first)
            cpu.reg_write(UC_ARM_REG_R1, second)
            cpu.reg_write(UC_ARM_REG_LR, 0x20000001)
            cpu.emu_start(entry | 1, 0x20000000, count=50000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x20000000)
            return cpu.reg_read(UC_ARM_REG_R0)

        def prepare():
            cpu.mem_write(shadow, bytes(1632))
            run(base+self.feature["entries"]["og_prepare"])
            return struct.unpack("<5I", cpu.mem_read(shadow, 20))

        populate(7)
        self.assertEqual(prepare(), (3, 0x47, 1, 7, len(stream)))
        self.assertEqual(cpu.mem_read(bank+0xc0070, len(stream)), stream)
        self.assertEqual(struct.unpack("<9H", cpu.mem_read(shadow+1612, 18)),
                         (20, 16, 2760, 1840, 2780, 2760, 20, 146, 1840))
        sent = []

        def transport(cpu, *_):
            sent.append(bytes(cpu.mem_read(cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1))))
            cpu.reg_write(UC_ARM_REG_R0, 0)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, transport, begin=0x1017ca84, end=0x1017ca84)
        self.assertEqual(run(0x10122982, shadow+1068, lengths), 0)
        self.assertEqual(len(sent), 92)
        self.assertEqual(b"".join(sent), stream[:14]+struct.pack("<HH", 28, 1840)+stream[18:])
        populate(9)
        self.assertEqual(prepare()[2:4], (2, 0))
        cpu.mem_write(bank+0xc0078, b"\x00")
        self.assertEqual(prepare()[2:4], (1, 9))
        cpu.mem_write(lengths+184, b"\x01")
        self.assertEqual(prepare()[2:], (0, 0, 0))
        cpu.mem_write(bank+0xbe014, b"\x00")
        self.assertEqual(prepare(), (3, 7, 0, 0, 0))

    def test_isp_and_codec_copies(self):
        from unicorn import arm_const as arm

        self.assertEqual(self.run_load(self.app)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        base, _ = self.relocated_image
        desc, context, stack = 0x20001000, 0x20002000, 0x20008000

        def call(entry, available=0):
            cpu.reg_write(arm.UC_ARM_REG_R0, desc)
            cpu.reg_write(arm.UC_ARM_REG_R1, available)
            cpu.reg_write(arm.UC_ARM_REG_SP, stack)
            cpu.reg_write(arm.UC_ARM_REG_LR, 0x20000001)
            cpu.emu_start((base+self.feature["entries"][entry]) | 1, 0x20000000, count=500)
            self.assertEqual(cpu.reg_read(arm.UC_ARM_REG_PC), 0x20000000)
            return cpu.reg_read(arm.UC_ARM_REG_R0)

        # Replay just the native builder's FX branch through its epilogue.
        cpu.mem_write(context+0x470, b"\x04")
        cpu.mem_write(desc+0x18, b"\x02")
        cpu.mem_write(stack+36, struct.pack("<I", 0x20000001))
        for reg, value in ((1, 0xfffffff0), (2, 1), (3, 0xd0000000), (4, desc),
                           (5, context), (9, 0), (10, 0), (11, 0)):
            cpu.reg_write(getattr(arm, f"UC_ARM_REG_R{reg}"), value)
        cpu.reg_write(arm.UC_ARM_REG_SP, stack)
        cpu.emu_start(0x10127ddb, 0x20000000, count=300)
        self.assertEqual(cpu.reg_read(arm.UC_ARM_REG_PC), 0x20000000)
        original = bytes(cpu.mem_read(desc, 104))
        size = 2*2064*1372
        self.assertEqual(call("og_expand_isp", size-1), 0)
        self.assertEqual(cpu.mem_read(desc, 104), original)
        self.assertEqual(call("og_expand_isp", size), 1)
        expected = bytearray(original)
        for off, rows in ((32, 1372), (36, 1372), (62, 1370)):
            struct.pack_into("<H", expected, off, rows)
        struct.pack_into("<I", expected, 48, 0xd0000000+2064*1372)
        self.assertEqual(cpu.mem_read(desc, 104), expected)
        self.assertEqual(call("og_expand_isp", size), 0)

        # Standby and encoder fixtures use the source plugin's layouts.
        view = bytearray(104)
        struct.pack_into("<7H", view, 24, 2, 1376, 1376, 1372, 770, 1372, 770)
        struct.pack_into("<3I", view, 44, 0xd0000000, 0xd0000000+1376*770, 1)
        struct.pack_into("<HHIHH", view, 60, 1372, 770, 1, 1920, 1080)
        cpu.mem_write(desc, bytes(view))
        self.assertEqual(call("og_expand_isp", 2*1376*912), 1)
        self.assertEqual(struct.unpack("<H", cpu.mem_read(desc+70, 2))[0], 1280)

        config = bytearray(112)
        struct.pack_into("<HH", config, 2, 2080, 1392)
        config[96] = 100
        cpu.mem_write(desc, bytes(config))
        self.assertEqual(call("og_crop_avc"), 1)
        self.assertEqual(struct.unpack("<BB2xI4H", cpu.mem_read(desc+96, 16)),
                         (100, 50, 1, 0, 11, 0, 10))
        self.assertEqual(call("og_crop_avc"), 0)

    def test_native_mode_indices(self):
        from unicorn import arm_const as arm

        self.assertEqual(self.run_load(self.app)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        ctx, bank = 0x20002000, 0xa97080c0
        cpu.mem_write(0xa18fa724, struct.pack("<I", bank))

        def until(start, stop, r0, r1):
            cpu.reg_write(arm.UC_ARM_REG_SP, 0x20008000)
            cpu.reg_write(arm.UC_ARM_REG_R0, r0)
            cpu.reg_write(arm.UC_ARM_REG_R1, r1)
            cpu.emu_start(start | 1, stop, count=300)
            self.assertEqual(cpu.reg_read(arm.UC_ARM_REG_PC), stop)
            return cpu.reg_read(arm.UC_ARM_REG_R0)

        # Stop before any sensor communication or changes to native state.
        for mode in range(3, 12):
            cpu.mem_write(ctx, bytes([mode]))
            self.assertEqual(until(0x1011b3aa, 0x1011b604, 2, ctx),
                             bank+0xbf3b0+(mode-1)*0x220)
            self.assertEqual(cpu.reg_read(arm.UC_ARM_REG_R1), bank+0xc13b0)
            self.assertEqual(until(0x1011d6b0, 0x1011d796, ctx, 0),
                             bank+0x4a60+(2*mode-1)*64)
            self.assertEqual(until(0x1011c4fa, 0x1011c59e, 1, ctx),
                             bank+0xf50+(2*mode+3)*80)
