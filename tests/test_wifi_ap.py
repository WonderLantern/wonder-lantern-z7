"""Replay the Z7 hotspot dispatch and its ARM926 radio adapter."""

import os
import struct
import unittest

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                              UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)

from z7_extensions import card_loader as loader
from z7_extensions.card_plan import MODULE
from z7_extensions.features import wifi_5ghz_z7 as wifi
from z7_extensions.platform.z7_380 import BASE
import test_photo_af_card as photo


STOP, STACK = 0x20000000, 0x20010000
SHARED = 0xA5000000
ROUTE = wifi.AP_TABLE - 8
STOCK = (2, 0xA1071513, 3, 0xA1071743, 4, 0xA1071995)
RADIO = 0xA12007F0


def pack(*values):
    return struct.pack(f"<{len(values)}I", *values)


def words(cpu, address, count=1):
    return struct.unpack(f"<{count}I", cpu.mem_read(address, count * 4))


def stub(cpu, address, function):
    def call(machine, *_):
        values = [machine.reg_read(reg) for reg in
                  (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        machine.reg_write(UC_ARM_REG_R0, function(*values) or 0)
        machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))
    cpu.hook_add(UC_HOOK_CODE, call, begin=address, end=address)


@unittest.skipUnless(os.environ.get("Z7_CARD_BUILD"), "requires a local paired build")
class WifiAPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = photo.PhotoAFCardTests()
        cls.fixture.setUpClass()
        cls.feature = cls.fixture.report["features"]["wifi_5ghz"]
        if "ap" not in cls.feature:
            raise unittest.SkipTest("requires --wifi-ap")
        cls.ap = cls.feature["ap"]

    def run_entry(self, cpu, entry, r0=0, r1=0):
        cpu.reg_write(UC_ARM_REG_SP, STACK)
        cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
        cpu.reg_write(UC_ARM_REG_R0, r0)
        cpu.reg_write(UC_ARM_REG_R1, r1)
        cpu.emu_start(entry | 1, STOP, count=25000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), STOP)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), STACK)

    def test_host_routes_publish_only_when_enabled(self):
        for enabled, app, status in ((0, self.fixture.app, 0), (1, None, 0),
                                     (1, self.fixture.app, 17), (1, self.fixture.app, 0)):
            with self.subTest(enabled=enabled, has_app=bool(app), status=status):
                state, *_ = self.fixture.run_load(app, config=bytearray(f"wifi_5ghz={enabled}\n".encode()))
                cpu = self.fixture.loader_cpu
                for page in (ROUTE & ~4095, SHARED):
                    cpu.mem_map(page, 4096)
                cpu.mem_write(ROUTE, pack(*STOCK))
                calls = []
                cpu.hook_del(self.fixture.loader_native_hooks[loader.ALLOCATE])

                def alloc(size, pool, *_):
                    self.assertEqual((size, pool), (self.ap["image_bytes"] + 63, 0))
                    calls.append("alloc")
                    return SHARED - 13

                def ipc(group, command, args, mode):
                    self.assertEqual((group, command, mode), (1, 0, 1))
                    self.assertEqual(words(cpu, args, 4), (ROUTE & ~31, 32, 0, 0))
                    calls.append("sync")
                    return status

                stub(cpu, loader.ALLOCATE, alloc)
                stub(cpu, 0x10309D96, ipc)
                stub(cpu, 0x101E9F38, lambda *_: None)
                stub(cpu, 0x1030BA8C, lambda cmd, *_: calls.append(cmd))
                self.run_entry(cpu, wifi.AP_SITE, STOP + 32)
                if not enabled or not app:
                    self.assertEqual(words(cpu, ROUTE, 6), STOCK)
                    self.assertEqual(calls, [0x5D])
                    continue
                self.assertEqual(state, loader.ACTIVE)
                if status:
                    self.assertEqual(words(cpu, ROUTE, 6), STOCK)
                    self.assertEqual(calls, ["alloc", "sync", "sync", 0x5D])
                    self.assertEqual(words(cpu, SHARED)[0], 0)
                    continue
                self.assertEqual(calls, ["alloc", "sync", 0x5D])
                self.assertEqual(words(cpu, SHARED)[0], 1)
                self.assertEqual(words(cpu, ROUTE, 6), (
                    2, (SHARED + self.ap["radio_stop_offset"]) | 1,
                    3, (SHARED + self.ap["ap_offset"]) | 1,
                    4, (SHARED + self.ap["stop_offset"]) | 1,
                ))
                relocated, _ = self.fixture.relocated_image
                preference = int(self.feature["menu"]["preference"], 16) + relocated - MODULE
                cpu.mem_write(preference, pack(0))
                self.run_entry(cpu, wifi.AP_SITE, STOP + 32)
                self.assertEqual(words(cpu, SHARED)[0], 0)
                self.assertEqual(calls, ["alloc", "sync", 0x5D, 0x5D])
                cpu.mem_write(ROUTE, pack(*STOCK))
                cpu.mem_write(SHARED + 64, pack(1))
                cpu.mem_write(preference, pack(1))
                self.run_entry(cpu, wifi.AP_SITE, STOP + 32)
                self.assertEqual(words(cpu, SHARED + 64), (0,))
                self.assertEqual(calls, ["alloc", "sync", 0x5D, 0x5D, "sync", 0x5D])

    def arm926(self, *, enabled=True, channels=(0x1006, 0xD034, 0xD024),
               fails=None, mismatch=False, starts=True):
        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(wifi.AUX_BASE, 0x205000)
        offset = wifi.AUX_SOURCE - BASE
        cpu.mem_write(wifi.AUX_BASE, self.fixture.main[offset:offset + 0x204a00])
        cpu.mem_map(SHARED, 4096)
        cpu.mem_map(STOP, 0x11000)
        offset = int(self.ap["image"], 16) - MODULE
        cpu.mem_write(SHARED, self.fixture.app[offset:offset + self.ap["image_bytes"]])
        cpu.mem_write(SHARED, pack(enabled))
        cpu.mem_write(RADIO, pack(1))
        request, config = STOP + 32, STOP + 256
        cpu.mem_write(request, bytes(12) + b"\x19\x03\0\0" + pack(0, config))
        cpu.mem_write(ROUTE, pack(
            2, (SHARED + self.ap["radio_stop_offset"]) | 1,
            3, (SHARED + self.ap["ap_offset"]) | 1,
            4, (SHARED + self.ap["stop_offset"]) | 1,
        ))
        cpu.mem_write(config + 0x7d, b"\x01")
        state = dict(band=2, channel=0x1006, country=pack(0x4141, 7, 0x4141))
        original = state.copy()
        log = []

        def change(key, value):
            log.append((key, value))
            if fails == key:
                return 1
            state["country" if key == "restore country" else key] = value
            return 0

        def iovar(name, data, size, setting):
            name = bytes(cpu.mem_read(name, 10)).split(b"\0", 1)[0]
            log.append((name, setting))
            if name == b"country":
                self.assertEqual(size, 12)
                if setting:
                    return change("restore country", bytes(cpu.mem_read(data, size)))
                cpu.mem_write(data, state["country"])
            else:
                self.assertEqual((name, size, setting), (b"chanspecs", 410, 0))
                self.assertEqual(words(cpu, data, 2), (0xD000, 100 << 16))
                cpu.mem_write(data, pack(len(channels), *channels))
            return 0

        def native(_, request, *_rest):
            if words(cpu, request)[0] == 0xFFFFFFFF:
                log.append(("reject",))
                return
            address = words(cpu, request + 4)[0]
            log.append(("native start", *cpu.mem_read(address, 1), *cpu.mem_read(address + 0x7d, 1)))
            if starts:
                cpu.mem_write(RADIO, pack(2))

        stub(cpu, 0xA1071742, native)
        stub(cpu, 0xA1071994, lambda *_: cpu.mem_write(RADIO, pack(1)))
        stub(cpu, 0xA1071512, lambda *_: cpu.mem_write(RADIO, pack(0)))
        stub(cpu, 0xA10BF28A, iovar)
        stub(cpu, 0xA10BF4E4, lambda value, *_: log.append(("up", value)))
        stub(cpu, 0xA10B425E, lambda value, *_: change("band", value))
        stub(cpu, 0xA10B4280, lambda address, *_: cpu.mem_write(address, pack(state["band"])))
        stub(cpu, 0xA10B0FA6, lambda address, length, rev, _: change(
            "country", pack(int.from_bytes(cpu.mem_read(address, length), "little"), rev, 0)))
        stub(cpu, 0xA10AFAB0, lambda value, *_: change("channel", value))
        stub(cpu, 0xA10C0332, lambda address, *_: cpu.mem_write(address, struct.pack(
            "<H", 0xD028 if mismatch and state["channel"] == 0xD024 else state["channel"])))
        self.run_entry(cpu, 0xA106FF90, r0=request)
        self.assertEqual(bytes(cpu.mem_read(config, 1)), b"\0")
        self.assertEqual(bytes(cpu.mem_read(config + 0x7d, 1)), b"\1")
        return cpu, request, state, original, log

    def test_arm926_start_stop_and_restore(self):
        cpu, request, state, original, log = self.arm926()
        self.assertIn(("native start", 36, 0), log)
        self.assertEqual((state["band"], state["channel"]), (1, 0xD024))
        cpu.mem_write(request + 13, b"\x04")
        self.run_entry(cpu, 0xA106FF90, r0=request)
        self.assertEqual(state, original)
        self.assertEqual(words(cpu, SHARED + 64), (0,))

    def test_stock_ap_band_and_explicit_channel(self):
        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(wifi.AUX_BASE, 0x205000)
        offset = wifi.AUX_SOURCE - BASE
        cpu.mem_write(wifi.AUX_BASE, self.fixture.main[offset:offset + 0x204a00])
        cpu.mem_map(STOP, 0x11000)
        request, config = STOP + 32, STOP + 256
        cpu.mem_write(request, pack(0, 1))
        cpu.mem_write(RADIO + 0x20, pack(1, 1, 0, 1))
        for address in (0xA10B0770, 0xA10B08A4, 0xA10B542C):
            stub(cpu, address, lambda *_: None)
        seen = []

        def pause(machine, *_):
            seen.append(machine.reg_read(UC_ARM_REG_R0))
            machine.emu_stop()

        hook = cpu.hook_add(UC_HOOK_CODE, pause, begin=0xA10B425E, end=0xA10B425E)
        cpu.reg_write(UC_ARM_REG_SP, STACK)
        cpu.reg_write(UC_ARM_REG_R1, request)
        cpu.emu_start(0xA10713B5, STOP, count=1000)
        cpu.hook_del(hook)
        self.assertEqual(seen, [2])

        cpu.mem_write(request, pack(0, config))
        for address in (0xA10CE350, 0xA10B2C3A, 0xA10B27AE):
            stub(cpu, address, lambda *_: None)
        stub(cpu, 0xA10B2AA2, lambda channel, *_: seen.append(channel))
        cpu.hook_add(UC_HOOK_CODE, lambda machine, *_: machine.emu_stop(),
                     begin=0xA1071840, end=0xA1071840)
        for channel, expected in ((6, [0x1006]), (36, [])):
            seen.clear()
            cpu.mem_write(config, bytes((channel,)))
            cpu.reg_write(UC_ARM_REG_SP, STACK)
            cpu.reg_write(UC_ARM_REG_R1, request)
            cpu.emu_start(0xA1071743, STOP, count=1000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0xA1071840)
            self.assertEqual(seen, expected)

    def test_arm926_stock_fallback_and_failed_restore(self):
        for options in (dict(enabled=False), dict(channels=(0x1006, 0xD034)),
                        dict(mismatch=True), dict(fails="country"), dict(starts=False)):
            with self.subTest(options=options):
                _, _, state, original, log = self.arm926(**options)
                expected = ("native start", 36, 0) if options.get("starts") is False else ("native start", 0, 1)
                self.assertIn(expected, log)
                self.assertEqual(state, original)
        cpu, request, _, _, log = self.arm926(channels=(), fails="restore country")
        self.assertIn(("reject",), log)
        self.assertEqual(words(cpu, SHARED + 64), (1,))
        cpu.mem_write(request + 13, b"\x02")
        self.run_entry(cpu, 0xA106FF90, r0=request)
        self.assertEqual(words(cpu, SHARED + 64), (0,))
