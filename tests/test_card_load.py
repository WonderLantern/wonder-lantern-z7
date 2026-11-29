"""Exercise the built resident loader in ARM with the native file ABI stubbed."""

import hashlib
import json
import os
from pathlib import Path
import struct
import unittest

from z7_extensions import card_loader as loader
from z7_extensions.card_plan import MAX_FILE, MODULE, default_settings_file
from z7_extensions.platform.z7_380 import BASE, SCATTER


@unittest.skipUnless(os.environ.get("Z7_CARD_BUILD"), "set Z7_CARD_BUILD to a local build output")
class CardLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(os.environ["Z7_CARD_BUILD"])
        cls.main = (directory / "loader.main.bin").read_bytes()
        cls.app = (directory / "Z7APP.BIN").read_bytes()
        cls.report = json.loads((directory / "build.json").read_text())

    def run_load(self, content, *, bad_ram=False, fail_read=False, config=None,
                 changes=(), settings_actions=(), short_write=False, auto_times=(), fail_app_attempts=0):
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
        cpu.mem_map(0xA24F1000, 8192)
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
        file_entries = {loader.PATH, loader.CLEAR, loader.OPEN, loader.READ, loader.CLOSE,
                        loader.CLOCK, 0x102D86E6, 0x1027C048, 0x10377236, 0x1037723A}
        instant, settings_cursor = 0, 0

        def native(cpu, pc, _, _data):
            nonlocal settings_cursor, fail_app_attempts
            args = [cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                                  UC_ARM_REG_R2, UC_ARM_REG_R3)]
            context, first, second, third = args
            result = loader.SUCCESS
            if pc in (0x10377236, 0x1037723A):
                self.assertEqual(context, 1)
                result = 0
            elif pc == loader.CLOCK:
                cpu.mem_write(context, struct.pack("<II", 0, instant))
            elif pc == loader.CLEAR:
                cpu.mem_write(context, bytes(first))
            elif pc == loader.PATH:
                cpu.mem_write(context, struct.pack("<I", first))
            elif pc == loader.OPEN:
                path = bytes(cpu.mem_read(word(context), 16)).split(b"\0", 1)[0]
                if path == loader.CARD_PATH.rstrip(b"\0"):
                    calls.append("open")
                    self.assertEqual((first, second), (0, 0))
                    if content is None or fail_app_attempts:
                        result = 0
                        fail_app_attempts = max(0, fail_app_attempts - 1)
                    else:
                        cpu.mem_write(context + 8, struct.pack("<I", 17))
                else:
                    self.assertEqual(path, b"A:\\Z7MENU.DAT")
                    self.assertIn(first, (0, 2))
                    self.assertEqual(second, 0)
                    if config is None:
                        result = 0
                    else:
                        settings_cursor = 0
                        cpu.mem_write(context + 8, struct.pack("<I", 18))
            elif pc == 0x102D86E6:
                self.assertEqual(word(context + 8), 18)
                self.assertEqual(second, 0)
                settings_cursor = first
                cpu.mem_write(third, struct.pack("<I", first))
                result = 1
            elif pc == 0x1027C048:
                self.assertEqual(context, 18)
                length = second // 2 if short_write else second
                config[settings_cursor:settings_cursor + length] = cpu.mem_read(first, length)
                cpu.mem_write(third, struct.pack("<I", length))
                result = 0
            else:
                handle = word(context + 8)
                if pc == loader.READ:
                    if handle == 17:
                        calls.append("read")
                        self.assertEqual((first, second), (MODULE, MAX_FILE + 1))
                        data = content[:second]
                        if fail_read:
                            result = 0
                    else:
                        self.assertEqual(handle, 18)
                        self.assertEqual(second, 33)
                        data = config[settings_cursor:settings_cursor + second]
                        settings_cursor += len(data)
                    cpu.mem_write(first, bytes(data))
                    cpu.mem_write(third, struct.pack("<I", len(data)))
                elif handle == 17:
                    calls.append("close")
                else:
                    self.assertEqual(handle, 18)
            cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for address in file_entries:
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        def execute(entry):
            cpu.reg_write(UC_ARM_REG_LR, end | 1)
            cpu.emu_start(entry | 1, end, count=150_000_000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), stack)

        entries = self.report["loader_functions"]
        if auto_times:
            for instant in auto_times:
                execute(int(entries["auto"], 16))
        else:
            execute(int(entries["load"], 16))
        settings = self.report["features"]["card_settings"]
        prefs = int(settings["grid"], 16)
        for index, value in enumerate(changes):
            cpu.mem_write(prefs + index * 4, struct.pack("<I", value))
        if changes:
            execute(int(settings["save"], 16))
        for action in settings_actions:
            execute(action)
        self.assertEqual(word(0xA24F182C), 0)
        self.assertEqual(word(0xA24F2DA4) >> 16, 0)
        self.restored_preferences = struct.unpack("<5I", cpu.mem_read(prefs, 20))
        return word(loader.STATE), word(0xA1836FB4), word(0xA18719FC), calls

    def test_card_settings_survive_fresh_load_and_partial_write(self):
        data = bytearray(default_settings_file())
        first = (4, 0xb1, 0xb75a, 0xc76d, 0xbd62)
        self.run_load(self.app, config=data, changes=first)
        self.run_load(self.app, config=data)
        self.assertEqual(self.restored_preferences, first)
        self.run_load(self.app, config=data, changes=(2, 0xb2, 0, 0, 0), short_write=True)
        self.run_load(self.app, config=data)
        self.assertEqual(self.restored_preferences, first)

    def test_settings_menu_actions_write_card_without_writing_native_settings(self):
        features = self.report["features"]
        data = bytearray(default_settings_file())
        actions = (
            features["grid"]["functions"]["center"],
            features["focal_length"]["menu"]["actions"]["off"],
            features["iso_double_click"]["menu"]["actions"]["on"],
            features["af_on_af_c"]["menu"]["actions"]["on"],
            features["menu_joystick"]["menu"]["actions"]["on"],
        )
        self.run_load(self.app, config=data, settings_actions=tuple(int(action, 16) for action in actions))
        self.run_load(self.app, config=data)
        self.assertEqual(self.restored_preferences, (4, 0xb2, 0xb75a, 0xc76d, 0xbd62))

    def test_missing_or_corrupt_settings_uses_defaults_without_writing(self):
        for data in (None, bytearray(32), bytearray(default_settings_file() + b"extra")):
            with self.subTest(data=data):
                before = bytes(data) if data is not None else None
                self.run_load(self.app, config=data)
                self.assertEqual(self.restored_preferences, (0, 0, 0, 0, 0))
                if data is not None:
                    self.run_load(self.app, config=data, changes=(2, 0xb2, 0, 0, 0))
                    self.assertEqual(data, before)

    def test_auto_retries_and_stops_when_active(self):
        state, _, _, calls = self.run_load(self.app, auto_times=(100, 599, 600, 1200), fail_app_attempts=1)
        self.assertEqual(state, loader.ACTIVE)
        self.assertEqual(calls, ["open", "open", "read", "close"])
        state, _, _, calls = self.run_load(None, auto_times=tuple(range(0, 6000, 500)))
        self.assertEqual(state, loader.READY)
        self.assertEqual(calls, ["open"] * loader.AUTO_ATTEMPTS)

    def test_valid_module_publishes_data(self):
        state, grid, custom, calls = self.run_load(self.app)
        self.assertEqual(state, loader.ACTIVE)
        self.assertEqual(grid, int(self.report["features"]["grid"]["metadata"], 16))
        self.assertEqual(custom, 0x00080037)
        self.assertEqual(calls, ["open", "read", "close"])

    def test_same_loader_accepts_two_compatible_module_payloads(self):
        updated = bytearray(self.app[:-32] + b"\0\0\0\0")
        struct.pack_into("<I", updated, 8, len(updated) - 64)
        updated += hashlib.sha256(updated).digest()
        self.assertNotEqual(updated, self.app)
        for app in (self.app, updated):
            with self.subTest(length=len(app)):
                self.assertEqual(self.run_load(app)[0], loader.ACTIVE)

    def test_valid_digest_does_not_override_abi_or_contract(self):
        for offset in (4, 20):
            with self.subTest(offset=offset):
                changed = bytearray(self.app[:-32])
                changed[offset] ^= 1
                changed += hashlib.sha256(changed).digest()
                self.assertEqual(self.run_load(changed)[0], loader.READY)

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
        preference = int(joystick["menu"]["preference"], 16)
        entry = int(joystick["handler"], 16)
        playback = 0x2B0003
        center = joy.JOYSTICK_CENTER
        combined = (0, 0, center | 0x40)
        cases = [
            (True, joy.MENU_ROOT, 0, combined, (0x40, 1, 0)),
            (True, playback, 1, combined, (0x40, 1, 0)),
            (True, playback, 1, (0, 0, center), (0, 1, 0)),
            (True, playback, 1, (0, 1, center), (0, 1, 0)),
            (True, playback, 1, (0, 1, 0), (0, 1, 0)),
            (True, playback, 1, (0, 0, 0), (0, 0, 0)),
            (True, playback, 4, combined, combined),
            (True, 0x15, 1, combined, combined),
            (False, playback, 1, combined, combined),
        ]
        cases.extend((True, playback, 1, (0, 0, direction), (direction, 0, 0))
                     for direction in (0x10, 0x20, 0x40, 0x80))
        for enabled, page, phase, original, expected in cases:
            with self.subTest(enabled=enabled, page=hex(page), phase=phase, original=original):
                cpu.mem_write(preference, struct.pack("<H", joy.ON_MARKER if enabled else 0))
                cpu.mem_write(item + 4, struct.pack("<I", page))
                cpu.mem_write(joy.PLAYBACK_ACTIVE, bytes([phase]))
                cpu.mem_write(report, struct.pack("<III", *original))
                cpu.reg_write(UC_ARM_REG_R0, report)
                cpu.reg_write(UC_ARM_REG_LR, finish | 1)
                cpu.emu_start(entry | 1, finish, count=512)
                self.assertEqual(struct.unpack("<III", cpu.mem_read(report, 12)), expected)
