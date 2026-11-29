"""Exercise the built resident loader in ARM with the native file ABI stubbed."""

import json
import os
from pathlib import Path
import struct
import unittest

from z7_extensions import card_loader as loader
from z7_extensions.card_plan import MAX_FILE, MODULE
from z7_extensions.platform.z7_380 import BASE, SCATTER


@unittest.skipUnless(os.environ.get("Z7_CARD_BUILD"), "set Z7_CARD_BUILD to a local build output")
class CardLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(os.environ["Z7_CARD_BUILD"])
        cls.main = (directory / "loader.main.bin").read_bytes()
        cls.app = (directory / "Z7APP.BIN").read_bytes()
        cls.report = json.loads((directory / "build.json").read_text())

    def run_load(self, content, *, bad_ram=False, fail_read=False):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
        from unicorn.arm_const import UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        scatter, ram, length, _ = SCATTER
        cpu.mem_map(ram, (length + 4095) & ~4095)
        cpu.mem_write(ram, self.main[scatter - BASE:scatter - BASE + length])
        cpu.mem_map(0xA29F8000, 4096)
        cpu.mem_write(0xA29F8FCC, b"\x99" * 44)
        cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
        stack, end = 0x20010000, 0x20000000
        cpu.mem_map(end, 0x11000)
        cpu.reg_write(UC_ARM_REG_SP, stack)
        cpu.reg_write(UC_ARM_REG_LR, end | 1)
        cpu.mem_write(loader.STATE, struct.pack("<I", loader.READY))
        if bad_ram:
            cpu.mem_write(0xA18719FC, bytes(4))

        def word(address):
            return struct.unpack("<I", cpu.mem_read(address, 4))[0]

        calls = []
        file_entries = {loader.PATH, loader.CLEAR, loader.OPEN, loader.READ, loader.CLOSE}
        def native(cpu, pc, _, _data):
            args = [cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                                  UC_ARM_REG_R2, UC_ARM_REG_R3)]
            context, first, second, third = args
            result = loader.SUCCESS
            if pc == loader.CLEAR:
                cpu.mem_write(context, bytes(first))
            elif pc == loader.PATH:
                cpu.mem_write(context, struct.pack("<I", first))
            elif pc == loader.OPEN:
                calls.append("open")
                self.assertEqual(cpu.mem_read(word(context), len(loader.CARD_PATH)), loader.CARD_PATH)
                self.assertEqual((first, second), (0, 0))
                if content is None:
                    result = 0
                else:
                    cpu.mem_write(context + 8, struct.pack("<I", 17))
            else:
                self.assertEqual(word(context + 8), 17)
                if pc == loader.READ:
                    calls.append("read")
                    self.assertEqual((first, second), (MODULE, MAX_FILE + 1))
                    data = content[:second]
                    cpu.mem_write(first, data)
                    cpu.mem_write(third, struct.pack("<I", len(data)))
                    if fail_read:
                        result = 0
                else:
                    calls.append("close")
            cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for address in file_entries:
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)
        entry = int(self.report["loader_functions"]["load"], 16)
        cpu.emu_start(entry | 1, end, count=150_000_000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), stack)
        return word(loader.STATE), word(0xA1836FB4), word(0xA18719FC), calls

    def test_authenticated_module_publishes_data(self):
        state, grid, custom, calls = self.run_load(self.app)
        self.assertEqual(state, loader.ACTIVE)
        self.assertEqual(grid, int(self.report["features"]["grid"]["metadata"], 16))
        self.assertEqual(custom, 0x00080037)
        self.assertEqual(calls, ["open", "read", "close"])

    def test_invalid_file_keeps_stock_tables(self):
        cases = [(None, False), (self.app[:-1], False),
                 (self.app[:-1] + bytes([self.app[-1] ^ 1]), False),
                 (self.app + b"x", False), (self.app, True)]
        for content, fail_read in cases:
            with self.subTest(length=len(content or b""), fail_read=fail_read):
                state, grid, custom, calls = self.run_load(content, fail_read=fail_read)
                self.assertEqual((state, grid, custom), (loader.READY, 0xA1871E08, 0x00080033))
                self.assertEqual(calls, ["open", "read", "close"] if content else ["open"])

    def test_native_preflight_failure_is_atomic(self):
        state, grid, custom, _ = self.run_load(self.app, bad_ram=True)
        self.assertEqual((state, grid, custom), (loader.READY, 0xA1871E08, 0))

    def test_f10_handler_in_loaded_binary(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0
        from z7_extensions.features import menu_joystick_z7 as joy

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
        cpu.mem_write(MODULE, self.app)
        for address in (joy.PREFERENCE, joy.MENU_STACK, joy.PLAYBACK_ACTIVE):
            cpu.mem_map(address & ~4095, 4096)
        box = 0x20000000
        cpu.mem_map(box, 4096)
        report, navigation, item = box, box + 0x80, box + 0x100
        finish = box + 0x200
        cpu.mem_write(joy.MENU_STACK, struct.pack("<I", navigation))
        cpu.mem_write(navigation + 8, struct.pack("<II", 1, item))
        cpu.mem_write(item, struct.pack("<I", item + 4))
        joystick = self.report["features"]["menu_joystick"]
        entry = int(joystick["handler"], 16)
        for enabled, page, phase, expected in (
            (True, joy.MENU_ROOT, 0, (0x40, 1, 0)),
            (True, 0x2B0003, 1, (0x40, 0, joy.JOYSTICK_CENTER)),
            (True, 0x2B0003, 4, (0, 0, joy.JOYSTICK_CENTER | 0x40)),
            (True, 0x15, 1, (0, 0, joy.JOYSTICK_CENTER | 0x40)),
            (False, 0x2B0003, 1, (0, 0, joy.JOYSTICK_CENTER | 0x40)),
        ):
            with self.subTest(enabled=enabled, page=hex(page), phase=phase):
                cpu.mem_write(joy.PREFERENCE, struct.pack("<H", joy.ON_MARKER if enabled else 0))
                cpu.mem_write(item + 4, struct.pack("<I", page))
                cpu.mem_write(joy.PLAYBACK_ACTIVE, bytes([phase]))
                cpu.mem_write(report, struct.pack("<III", 0, 0, joy.JOYSTICK_CENTER | 0x40))
                cpu.reg_write(UC_ARM_REG_R0, report)
                cpu.reg_write(UC_ARM_REG_LR, finish | 1)
                cpu.emu_start(entry | 1, finish, count=512)
                self.assertEqual(struct.unpack("<III", cpu.mem_read(report, 12)), expected)
