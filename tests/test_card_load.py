"""Exercise the built loader and card features in ARM."""

import hashlib
import json
import os
from pathlib import Path
import struct
import unittest

from z7_extensions import card_loader as loader
from z7_extensions.card_plan import MAX_FILE, MODULE, WORKSPACE, default_settings_file
from z7_extensions.card_relocation import IMAGE_CAPACITY
from z7_extensions.platform.z7_380 import BASE, SCATTER


@unittest.skipUnless(os.environ.get("Z7_CARD_BUILD"), "set Z7_CARD_BUILD to a local build output")
class CardLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(os.environ["Z7_CARD_BUILD"])
        cls.main = (directory / "loader.main.bin").read_bytes()
        cls.app = (directory / "Z7APP.BIN").read_bytes()
        cls.report = json.loads((directory / "build.json").read_text())
        if cls.report["abi"] >= 7:
            raise unittest.SkipTest("use the cached photo AF loader tests for this ABI")

    def run_load(self, content, *, bad_ram=False, fail_read=False, config=None,
                 changes=(), settings_actions=(), short_write=False, auto_times=(), fail_app_attempts=0,
                 config_failures=(), photo_area=None, master_enabled=True,
                 allocation=0xA3000120, stage_allocation=0xA3400300, a4=None, f2_assignments=None):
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
            if "firmware_menu" in self.report["features"]:
                original = cpu.mem_read(0xA1827408, 1)[0]
                cpu.mem_write(0xA1827408, bytes([original ^ 1]))

        def word(address):
            return struct.unpack("<I", cpu.mem_read(address, 4))[0]

        calls = []
        file_entries = {loader.PATH, loader.CLEAR, loader.OPEN, loader.READ, loader.CLOSE,
                        loader.CLOCK, 0x102D86E6, 0x1027C048, 0x10377236, 0x1037723A}
        photo_af = self.report['abi'] >= 7
        native_f2 = {0x1048: 0xA24F1898, 0x104C: 0xA24F18A8, 0x1054: 0xA24F18C8, 0x1057: 0xA24F18D4}
        if photo_af:
            if master_enabled and "master_switch" in self.report["features"]:
                from z7_extensions.features.firmware_menu_z7 import MASTER_PREF, MASTER_ON
                cpu.mem_write(MASTER_PREF, struct.pack("<H", MASTER_ON))
            cpu.mem_map(0xA238C000, 4096)
            file_entries.add(0x104065A4)
            if f2_assignments is not None:
                file_entries.add(0x104065B0)
            for address, value in zip(native_f2.values(), f2_assignments or (0, 0, 0, 0)):
                cpu.mem_write(address, struct.pack("<I", value))
        if photo_area is not None:
            file_entries.add(0x104065B0)
            cpu.mem_map(0xA24E3000, 4096)
            native_f2[0x402] = 0xA24E3044
            cpu.mem_write(0xA24E3044, struct.pack("<I", photo_area))
        if a4 is not None:
            cpu.mem_map(0xA24E1000, 0x1000)
            cpu.mem_write(0xA24F1784, struct.pack("<I", a4))
            file_entries.add(0x104065B0)
        cached = self.report['abi'] >= 6
        capacity = self.report.get("cached_image_limit", IMAGE_CAPACITY)
        file_limit = self.report.get("card_file_limit", MAX_FILE)
        if cached:
            file_entries.update((loader.ALLOCATE, loader.FREE))
            if allocation:
                cpu.mem_map(allocation & ~4095, (capacity + 0x11fff) & ~4095)
            if photo_af and stage_allocation:
                cpu.mem_map(stage_allocation & ~4095, (file_limit + 0x1fff) & ~4095)
        self.instant = settings_cursor = 0
        self.config_opens = 0

        def native(cpu, pc, _, _data):
            nonlocal settings_cursor, fail_app_attempts, config_failures
            args = [cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                                  UC_ARM_REG_R2, UC_ARM_REG_R3)]
            context, first, second, third = args
            result = loader.SUCCESS
            if pc == loader.ALLOCATE:
                if photo_af and context == file_limit + 1:
                    calls.append("allocate_staging")
                    result = stage_allocation
                else:
                    self.assertEqual((context, first), (capacity + 0xffff, 0))
                    calls.append('allocate')
                    result = allocation
            elif pc == loader.FREE:
                if photo_af and context == stage_allocation:
                    calls.append("free_staging")
                else:
                    self.assertEqual(context, allocation)
                    calls.append('free')
            elif pc in (0x10377236, 0x1037723A):
                self.assertNotIn("firmware_menu", self.report["features"],
                                 "A firmware-menu grid choice drew while settings were open")
                self.assertEqual(context, 1)
                result = 0
            elif pc == 0x104065A4:
                result = word(native_f2[context])
            elif pc == 0x104065B0:
                cpu.mem_write(native_f2[context] if context in native_f2 else 0xA24F1784,
                              struct.pack("<I", first))
                result = 1
            elif pc == loader.CLOCK:
                cpu.mem_write(context, struct.pack("<II", 0, self.instant))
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
                elif path in (b"A:\\Z7MENU.DAT", b"A:\\Z7CONFIG.DAT"):
                    self.assertIn(first, (0, 2))
                    self.assertEqual(second, 0)
                    self.assertEqual(path, b"A:\\Z7CONFIG.DAT" if photo_af else b"A:\\Z7MENU.DAT")
                    self.config_opens += 1
                    if config is None or config_failures[:1] == ("open",):
                        config_failures = config_failures[1:]
                        result = 0
                    else:
                        settings_cursor = 0
                        cpu.mem_write(context + 8, struct.pack("<I", 18))
                else:
                    self.fail(f"Unexpected card file {path!r}")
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
                        self.assertEqual((first, second), (stage_allocation if photo_af else MODULE, file_limit + 1))
                        data = content[:second]
                        if fail_read:
                            result = 0
                    else:
                        self.assertEqual(handle, 18)
                        self.assertEqual(second, 1537 if photo_af else 33)
                        data = config[settings_cursor:settings_cursor + second]
                        settings_cursor += len(data)
                        if config_failures[:1] == ("read",):
                            result = 0
                            config_failures = config_failures[1:]
                    cpu.mem_write(first, bytes(data))
                    cpu.mem_write(third, struct.pack("<I", len(data)))
                elif handle == 17:
                    calls.append("close")
                else:
                    self.assertEqual(handle, 18)
                    if config_failures[:1] == ("close",):
                        result = 0
                        config_failures = config_failures[1:]
            cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        self.loader_native_hooks = {
            address: cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)
            for address in file_entries
        }

        def execute(entry):
            cpu.reg_write(UC_ARM_REG_LR, end | 1)
            cpu.emu_start(entry | 1, end, count=150_000_000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), stack)

        entries = self.report["loader_functions"]
        if auto_times:
            for self.instant in auto_times:
                execute(int(entries["auto"], 16))
        else:
            execute(int(entries["load"], 16))
        settings = self.report["features"]["card_settings"]
        active = word(loader.ACTIVE_IMAGE) if cached else MODULE
        delta = active - MODULE if active else 0
        prefs = int(settings["grid"], 16) + delta
        for index, value in enumerate(changes):
            cpu.mem_write(prefs + index * 4, struct.pack("<I", value))
        if changes:
            execute(int(settings["save"], 16) + delta)
        for action in settings_actions:
            execute(action + delta)
        self.assertEqual(word(0xA24F182C), 0)
        self.assertEqual(word(0xA24F2DA4) >> 16, 0)
        self.restored_preferences = struct.unpack("<5I", cpu.mem_read(prefs, 20))
        self.wide_area_enabled = word(int(self.report["features"]["wide_area_af"]["menu"]["preference"], 16) + delta)
        if cached and active:
            self.relocated_image = active, bytes(cpu.mem_read(active, capacity))
        self.loader_cpu = cpu
        self.histogram_rect = bytes(cpu.mem_read(0xA18273DE, 8))
        self.category_count = word(0xA18719CC)
        return word(loader.STATE), word(0xA1836FB4), word(0xA18719FC), calls

    def activate_cached_image(self, cpu, *, state_mapped=False):
        if self.report['abi'] < 6:
            return 0
        self.assertEqual(self.run_load(self.app)[0], loader.ACTIVE)
        address, image = self.relocated_image
        cpu.mem_map(address, (len(image) + 4095) & ~4095)
        cpu.mem_write(address, image)
        cpu.mem_map(WORKSPACE & ~4095, 4096)
        if not state_mapped:
            cpu.mem_map(loader.STATE & ~4095, 4096)
        cpu.mem_write(loader.STATE, struct.pack('<I', loader.ACTIVE))
        cpu.mem_write(loader.ACTIVE_IMAGE, struct.pack('<I', address))
        return address - MODULE

    def horizon_frames(self, state, *, evf=False):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_MODE_THUMB
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R3, UC_ARM_REG_SP,
        )

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        framebuffer, scratch, stack = 0x30000000, 0x40000000, 0x40002000
        width, height = (1280, 960) if evf else (720, 480)
        frame_size = width * height * 4
        cpu.mem_map(framebuffer, (frame_size + 4095) & ~4095)
        cpu.mem_map(scratch, 0x2000)
        for page in (0xA181C000, 0xA1821000, 0xA1823000, 0xA1829000, 0xA201D000,
                     0xA24E1000, loader.STATE & ~4095, WORKSPACE & ~4095):
            cpu.mem_map(page, 4096)
        cached = self.report['abi'] >= 6 and state == loader.ACTIVE
        canvas_reads = 0
        if cached:
            active, image = self.relocated_image
            cpu.mem_map(active, (len(image) + 4095) & ~4095)
            cpu.mem_write(active, image)
            cpu.mem_write(loader.ACTIVE_IMAGE, struct.pack('<I', active))

            def count_canvas_reads(*_):
                nonlocal canvas_reads
                canvas_reads += 1

            cpu.hook_add(UC_HOOK_MEM_READ, count_canvas_reads,
                         begin=framebuffer, end=framebuffer + frame_size - 1)
        cpu.mem_write(loader.STATE, struct.pack("<I", state))
        cpu.mem_write(0xA1821374, struct.pack("<I", 1))
        cpu.mem_write(0xA1821380, struct.pack("<I", 2))
        cpu.mem_write(0xA181C764, struct.pack("<I", 4 if evf else 1))
        cpu.mem_write(0xA18237C6, bytes([2 if evf else 0]))
        widget = scratch + 0x400
        cpu.mem_write(0xA18293E8, struct.pack("<I", widget))
        cpu.mem_write(scratch, struct.pack("<HH", width, height))

        size, sync, buffer, read_pose, read_direction, cacheable, clean, dirty = (
            0x1043519A, 0x103FA746, 0x101E3DDE, 0x104070DE, 0x104070E2, 0x101E3E2A, 0x101E9FAC, 0x103FB302
        )
        results = {size: 1, buffer: framebuffer, read_direction: 0, cacheable: 1}
        calls = []
        angles = b""

        def native(cpu, pc, _, _data):
            calls.append(pc)
            if pc == buffer:
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 1)
            if pc == size:
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 4 if evf else 1)
                cpu.mem_write(cpu.reg_read(UC_ARM_REG_R3), struct.pack("<HH", width, height))
            if pc == clean:
                address = cpu.reg_read(UC_ARM_REG_R0)
                length = cpu.reg_read(UC_ARM_REG_R1)
                if cached:
                    self.assertEqual((address % 64, length % 64), (0, 0))
                    self.assertLessEqual(framebuffer, address)
                    self.assertLessEqual(address + length, framebuffer + frame_size)
                    self.assertLessEqual(length, 65536)
                else:
                    self.assertEqual((address, length), (framebuffer, 0x4B0000))
            if cached and pc == axis:
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 90 if calls.count(axis) == 2 else 0)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R1), 0)
            if pc == dirty:
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), widget)
            if pc == read_pose:
                cpu.mem_write(cpu.reg_read(UC_ARM_REG_R0), angles)
            if pc in results:
                cpu.reg_write(UC_ARM_REG_R0, results[pc])
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        # Replay the real stock erase prologue and dispatch, substituting
        # just the rectangle, the two axis jobs and the native publisher.
        rectangle, axis, publish_stock = 0x10465490, 0x10465AC6, 0x103FCB46
        if cached:
            for address in (rectangle, axis, publish_stock):
                cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)
        update_other_widgets = 0x102F5750
        for address in (size, sync, buffer, read_pose, read_direction, cacheable, clean, dirty, update_other_widgets):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        end = scratch + 0x100

        def execute(entry):
            nonlocal canvas_reads
            canvas_reads = 0
            cpu.reg_write(UC_ARM_REG_LR, end | 1)
            cpu.reg_write(UC_ARM_REG_SP, stack)
            cpu.reg_write(UC_ARM_REG_R0, scratch if evf else widget)
            # A 1280x960 full-surface scan would exceed the EVF budget.
            cpu.emu_start(entry | 1, end, count=3_000_000 if evf else 8_000_000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), stack)
            if cached:
                self.assertLess(canvas_reads, 20000)

        execute(0x102F57AE)  # Native output dispatch and horizon registration.
        self.assertEqual(cpu.mem_read(0xA18293E4, 1)[0], 3 if evf else 1)
        self.assertEqual(cpu.mem_read(widget + 0x4C, 4), struct.pack("<I", 0x104663A3))
        hud = framebuffer + (height // 2 * width + width // 2 - 80) * 4
        hud_pixel = b"\x01\x02\x03\xff"
        cpu.mem_write(hud, hud_pixel)
        blank = bytes(cpu.mem_read(framebuffer, frame_size))
        setup = [size]
        publish = [buffer, cacheable, buffer, clean]
        frames = []
        for page, roll, pitch in ((3, 0, 0), (3, 24, 16), (5, 90, 350), (5, 90, 90)):
            cpu.mem_write(0xA201D65A, bytes([page]))
            angles = struct.pack("<3i", roll << 16, pitch << 16, 0)
            calls.clear()
            execute(0x104663A2)
            prefix = setup + [read_pose, read_direction, sync, buffer]
            if cached:
                if not frames:
                    prefix += [rectangle, axis, axis, publish_stock, sync]
                self.assertEqual(calls[:len(prefix)], prefix)
                self.assertEqual(calls[-1], dirty)
                self.assertEqual(set(calls[len(prefix):-1]), {clean})
            else:
                self.assertEqual(calls, prefix + publish + [dirty])
            self.assertEqual(cpu.mem_read(hud, 4), hud_pixel)
            frames.append(bytes(cpu.mem_read(framebuffer, frame_size)))

        angles = struct.pack("<3i", 0, 0, 0)
        if cached:
            for page in (3, 5):
                cpu.mem_write(0xA201D65A, bytes([page]))
                calls.clear()
                if not evf:
                    cpu.mem_write(0xA18293E8, bytes(4))
                    execute(0x104663A2)
                    self.assertEqual(calls, [])
                    cpu.mem_write(0xA18293E8, struct.pack("<I", widget))
                cpu.mem_write(0xA18293E4, bytes(1))
                execute(0x104663A2)
                self.assertEqual(calls, [])
                cpu.mem_write(0xA18293E4, bytes([3 if evf else 1]))
                results[buffer] = 0
                execute(0x104663A2)
                self.assertEqual(calls, setup + [read_pose, read_direction, sync, buffer])
                results[buffer] = framebuffer
                execute(0x104663A2)
                self.assertNotIn(axis, calls)
        execute(0x104663A2)
        self.assertNotEqual(cpu.mem_read(framebuffer, frame_size), blank)
        calls.clear()
        execute(0x10465C34)
        if cached:
            self.assertEqual(calls[:3], setup + [sync, buffer])
            self.assertEqual(set(calls[3:]), {clean})
        else:
            self.assertEqual(calls, setup + [sync, buffer] + publish)
        self.assertEqual(cpu.mem_read(framebuffer, frame_size), blank)

        cpu.mem_write(0xA201D65A, b"\x01")
        calls.clear()
        execute(0x104663A2)
        self.assertEqual(calls, setup + [dirty])
        self.assertEqual(cpu.mem_read(framebuffer, frame_size), blank)
        if cached:
            # A different buffer after wake may receive a clear before paint.
            framebuffer += 0x800000
            cpu.mem_map(framebuffer, (frame_size + 4095) & ~4095)
            results[buffer] = framebuffer
            calls.clear()
            execute(0x10465C34)
            self.assertEqual(calls[:8], setup + [sync, buffer, rectangle, axis, axis, publish_stock, sync])
            cpu.mem_write(0xA201D65A, bytes([5]))
            calls.clear()
            execute(0x104663A2)
            self.assertNotIn(axis, calls)
            self.assertTrue(any(cpu.mem_read(framebuffer, frame_size)))
        return frames, blank

    def test_cached_heap_relocation_and_sparse_horizon(self):
        if self.report['abi'] != 6:
            self.skipTest('requires the ABI 6 cached module build')
        for address in (0xA3000120, 0xA8007850):
            with self.subTest(address=hex(address)):
                state, _, _, calls = self.run_load(self.app, config=bytearray(default_settings_file()),
                                                    allocation=address)
                self.assertEqual(state, loader.ACTIVE)
                self.assertEqual(calls, ['open', 'read', 'close', 'allocate'])
                self.assertEqual(struct.unpack('<4h', self.histogram_rect), (466, 296, 628, 378))
                self.assertEqual(self.relocated_image[0], (address + 0xffff) & ~0xffff)
                for output in (False, True):
                    frames, blank = self.horizon_frames(loader.ACTIVE, evf=output)
                    self.assertEqual(len(set(frames[:3])), 3)
                    self.assertTrue(all(frame != blank for frame in frames[:3]))
                    self.assertEqual(frames[3], blank)
        state, _, _, calls = self.run_load(self.app, allocation=0)
        self.assertEqual((state, calls), (loader.READY, ['open', 'read', 'close', 'allocate']))
        self.assertEqual(struct.unpack('<4h', self.histogram_rect), (475, 269, 675, 370))
        state, _, _, calls = self.run_load(self.app, bad_ram=True)
        self.assertEqual((state, calls), (loader.READY, ['open', 'read', 'close', 'allocate', 'free']))
        self.assertEqual(struct.unpack('<4h', self.histogram_rect), (475, 269, 675, 370))
        broken = bytearray(self.app[:-32])
        end = 64 + struct.unpack_from('<I', broken, 8)[0]
        struct.pack_into('<I', broken, end, 64)
        state, _, _, calls = self.run_load(bytes(broken) + hashlib.sha256(broken).digest())
        self.assertEqual((state, calls), (loader.READY, ['open', 'read', 'close']))

    def test_horizon_draws_and_clears_without_module_memory(self):
        if self.report['abi'] == 6:
            self.skipTest('requires the ABI 5 resident Type A renderer')
        # Leaving the card memory unmapped also catches accidental dependency on
        # its renderer after the loader has entered the ACTIVE state.
        frames, blank = self.horizon_frames(loader.READY)
        self.assertEqual(self.horizon_frames(loader.ACTIVE), (frames, blank))
        self.assertEqual(len(set(frames[:3])), 3)
        self.assertTrue(all(frame != blank for frame in frames[:3]))
        self.assertEqual(frames[3], blank)

    def test_evf_uses_native_primary_canvas_at_viewfinder_resolution(self):
        state = loader.READY
        if self.report['abi'] == 6:
            self.assertEqual(self.run_load(self.app)[0], loader.ACTIVE)
            state = loader.ACTIVE
        evf, _ = self.horizon_frames(state, evf=True)
        lcd, _ = self.horizon_frames(state)
        for evf_frame, lcd_frame in zip(evf, lcd, strict=True):
            offset = 280 * 4
            center = b"".join(
                evf_frame[row * 1280 * 4 + offset:row * 1280 * 4 + offset + 720 * 4]
                for row in range(240, 720)
            )
            self.assertEqual(center, lcd_frame)

    def test_histogram_draws_compact_monitor_and_preserves_other_outputs(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

        stop, widget = 0x20000000, 0x20001000
        scatter, ram, length, _ = SCATTER
        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(ram, (length + 4095) & ~4095)
        cpu.mem_write(ram, self.main[scatter - BASE:scatter - BASE + length])
        cpu.mem_map(stop, 0x3000)
        cpu.mem_map(0xA201D000, 0x2000)
        cpu.mem_map(0xA24E1000, 0x1000)
        self.activate_cached_image(cpu, state_mapped=True)
        if self.report['abi'] >= 6:
            cpu.mem_write(0xA18273DE, self.histogram_rect)

        counts = [0] * 256
        counts[0], counts[3], counts[255] = 40, 1, 200
        cpu.mem_write(0xA201DF88, struct.pack("<256I", *counts))
        draws, published = [], []
        canvas = 0x30000000
        display_size = stop + 0x2000
        cpu.mem_write(0xA1821374, struct.pack("<I", 7))
        cpu.mem_write(display_size, struct.pack("<HH", 720, 480))
        scale = 100

        def native(cpu, pc, _, _data):
            first = cpu.reg_read(UC_ARM_REG_R0)
            second = cpu.reg_read(UC_ARM_REG_R1)
            if pc == 0x10170AD4:  # Copy the selected rectangle from the widget table.
                size = cpu.reg_read(UC_ARM_REG_R2)
                cpu.mem_write(first, bytes(cpu.mem_read(second, size)))
            elif pc == 0x103EA09E:
                cpu.reg_write(UC_ARM_REG_R0, scale)
            elif pc in (0x102F14C2, 0x102F7AD0):
                draws.append((second, struct.unpack("<4h", cpu.mem_read(first, 8))))
            elif pc == 0x103FA36A:
                self.assertEqual(first, 0)
                cpu.reg_write(UC_ARM_REG_R0, display_size)
            elif pc == 0x101E3DDE:
                self.assertEqual(first, 7)
                cpu.reg_write(UC_ARM_REG_R0, canvas)
            elif pc == 0x101E3E2A:
                self.assertEqual(first, canvas)
                cpu.reg_write(UC_ARM_REG_R0, 1)
            elif pc == 0x101E9FAC:
                published.append((first, second))
            else:
                published.append(first)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for address in (0x10170AD4, 0x103EA09E, 0x102F14C2, 0x102F7AD0, 0x103FCB46,
                        0x103FA36A, 0x101E3DDE, 0x101E3E2A, 0x101E9FAC):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        def draw(output, active=True, *, page=2, expected_publish=None):
            draws.clear()
            published.clear()
            cpu.mem_write(0xA18237C6, bytes([output]))
            cpu.mem_write(0xA201D65A, bytes([page]))
            cpu.mem_write(widget + 0x28, struct.pack("<I", active))
            cpu.reg_write(UC_ARM_REG_SP, stop + 0x2800)
            cpu.reg_write(UC_ARM_REG_R0, widget)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(0x102F1545, stop, count=12000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
            self.assertEqual(published, [int(output == 1) if expected_publish is None else expected_publish])

        draw(0)
        self.assertEqual(draws[:4], [(0x2F2, (466, 296, 162, 82)),
                                    (0x2D3, (507, 296, 1, 82)),
                                    (0x2D3, (547, 296, 1, 82)),
                                    (0x2D3, (587, 296, 1, 82))])
        self.assertEqual([rect for ink, rect in draws if ink == 1],
                         [(467, 345, 2, 32), (469, 376, 2, 1), (625, 297, 2, 80)])
        self.assertEqual(draws[-4:], [(0x2D3, (466, 296, 162, 1)),
                                     (0x2D3, (466, 377, 162, 1)),
                                     (0x2D3, (466, 297, 1, 80)),
                                     (0x2D3, (627, 297, 1, 80))])
        scale = 0
        draw(0)
        self.assertEqual(len(draws), 8)
        draw(0, active=False)
        self.assertEqual(draws, [(0x2EB, (466, 296, 628, 378))])

        scale = 100
        for output, bounds, ink in ((1, (617, 316, 200, 101), 1),
                                    (2, (979, 731, 200, 101), 0x2F6)):
            with self.subTest(output=output):
                draw(output)
                x, y, width, height = bounds
                self.assertEqual(draws[0], (0x2F2, bounds))
                self.assertEqual([rect for color, rect in draws if color == ink],
                                 [(x, y + 61, 2, 40), (x + 2, y + 100, 2, 1),
                                  (x + width - 2, y, 2, height)])

        if self.report['abi'] >= 6:
            start = (296 * 720 + 466) * 4 & ~63
            end = ((377 * 720 + 628) * 4 + 63) & ~63
            chart_publish = (canvas + start, end - start)
            draw(0, page=3, expected_publish=chart_publish)
            self.assertEqual([rect for color, rect in draws if color == 1],
                             [(467, 345, 4, 32), (623, 297, 4, 80)])
            self.assertEqual(len(draws), 10)
            # Incompatible canvas dimensions retain the native publisher.
            cpu.mem_write(display_size, struct.pack("<HH", 1280, 960))
            draw(0, page=3)
            cpu.mem_write(display_size, struct.pack("<HH", 720, 480))
            dense = [0] * 256
            for column in range(80):
                for index in range(column * 256 // 80, (column + 1) * 256 // 80):
                    dense[index] = 2 + (column % 2) * 40 + column // 2
            cpu.mem_write(0xA201DF88, struct.pack("<256I", *dense))
            draw(0)
            self.assertEqual(len([rect for color, rect in draws if color == 1]), 80)
            draw(0, page=3, expected_publish=chart_publish)
            self.assertLessEqual(len([rect for color, rect in draws if color == 1]), 40)
            cpu.mem_write(0xA201DF88, struct.pack('<256I', *([20] * 256)))
            draw(0)
            self.assertEqual([rect for color, rect in draws if color == 1], [(467, 361, 160, 16)])
            cpu.mem_write(loader.STATE, struct.pack('<I', loader.READY))
            cpu.mem_unmap(self.relocated_image[0], (len(self.relocated_image[1]) + 4095) & ~4095)
            cpu.mem_write(0xA18273DE, self.main[scatter - BASE + 0x273DE:scatter - BASE + 0x273E6])
            draw(0)
            self.assertEqual(draws[0], (0x2F2, (475, 269, 200, 101)))
            self.assertEqual(len([rect for color, rect in draws if color == 1]), 100)

    def test_photo_disp_selection_survives_lcd_evf_switch(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        stop = 0x20000000
        self.activate_cached_image(cpu)
        if self.report['abi'] < 6:
            for address in (loader.STATE & ~4095, WORKSPACE & ~4095):
                cpu.mem_map(address, 4096)
        for address in (stop, 0xA181C000, 0xA1815000, 0xA1823000, 0xA1827000, 0xA1829000,
                        0xA18E8000, 0xA201D000, 0xA201F000, 0xA24E1000, 0xA24F1000, 0xA24F6000,
                        0xA2900000):
            cpu.mem_map(address, 4096)
        output, mode, movie, page = 0xA18237C6, 0xA18293E4, 0xA24E1E00, 0xA201D65A
        output_mask, shared_setting, old_evf_setting = 0xA181C764, 0xA24F6BCC, 0xA24F6BD0
        master = self.report["features"].get("master_switch")
        if master:
            pref = int(master["preference"], 16)
            cpu.mem_map(pref & ~4095, 4096)
            cpu.mem_write(pref, struct.pack("<H", int(master["on_marker"], 16)))
        cpu.mem_write(shared_setting, struct.pack("<I", 3))
        cpu.mem_write(old_evf_setting, struct.pack("<I", 3))
        cpu.mem_write(0xA24F1828, struct.pack("<I", 1))

        def native(machine, address, *_):
            result = 0
            if address == 0x1007013A:
                result = 1
            machine.reg_write(UC_ARM_REG_R0, result)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        for address in (0x10170944, 0x1017093E, 0x1007013A, 0x10070056,
                        0x1007007A, 0x1007017A, 0x10091EAC, 0x101BAA60,
                        0x1030D50C, 0x103EB7C4, 0x103EBB42,
                        0x103EA09E, 0x103681A4, 0x10367C5A, 0x103ED03C, 0x10369214, 0x10369248):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        def call(entry, arg=0):
            cpu.reg_write(UC_ARM_REG_SP, stop + 0xFF0)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.reg_write(UC_ARM_REG_R0, arg)
            cpu.emu_start(entry | 1, stop, count=5000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
            return cpu.reg_read(UC_ARM_REG_R0)

        def select(target):
            cpu.mem_write(output_mask, struct.pack("<I", 1 << target))
            cpu.mem_write(output, bytes([target]))
            cpu.mem_write(mode, bytes([target + 1]))
            call(0x10368F5A)  # Native reload of the current DISP preference.
            return cpu.mem_read(page, 1)[0]

        self.assertEqual(select(0), 3)
        self.assertEqual(select(2), 3)
        self.assertEqual(cpu.mem_read(shared_setting, 4), struct.pack("<I", 3))

        # Every journaled page is restored, including the card-only page 5.
        for value in (0, 1, 2, 3, 5):
            cpu.mem_write(shared_setting, struct.pack("<I", value))
            self.assertEqual(select(0), value)
        cpu.mem_write(shared_setting, struct.pack("<I", 4))
        self.assertEqual(select(0), 4)
        self.assertEqual(select(2), 0)  # LCD-only info screen maps to detailed live view.

        # The restored combined page still cycles into the card horizon page.
        cpu.mem_write(shared_setting, struct.pack("<I", 3))
        self.assertEqual(select(0), 3)
        call(0x1037061C)  # Native DISP key handler and property write.
        self.assertEqual(select(0), 5)
        call(0x1037061C)
        self.assertEqual(select(0), 4)
        self.assertEqual(select(2), 0)
        self.assertEqual(select(0), 4)
        self.assertEqual(select(2), 0)
        call(0x1037061C)
        self.assertEqual(select(0), 1)
        for expected in (1, 2, 3, 5, 0):
            self.assertEqual(select(2), expected)
            if expected:
                call(0x1037061C)
        self.assertEqual(cpu.mem_read(old_evf_setting, 4), struct.pack("<I", 3))
        select(1)
        call(0x103673AC)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 0x2F16)
        cpu.mem_write(movie, struct.pack("<I", 1))
        call(0x103673AC)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 0x2F18)

        if self.report['abi'] < 6:
            return

        scatter, ram, _, _ = SCATTER
        widget = 0xA1827404
        stock_widget = self.main[scatter + widget - ram - BASE:scatter + widget - ram - BASE + 48]
        active_widget = bytes(self.loader_cpu.mem_read(widget, 48))
        widget_state, = struct.unpack_from("<I", stock_widget, 44)
        cpu.mem_write(movie, bytes(4))
        cpu.mem_write(old_evf_setting, struct.pack("<I", 1))
        cpu.mem_write(0xA201D318, b"\x01")  # Fresh ISP histogram sample.
        cpu.mem_write(0xA1815CDC, b"\x09")  # Photo live view.

        def switch(target):
            call(0x103FED9E, 1 << target)  # Native LCD/EVF output-mask change.
            cpu.mem_write(output, bytes([target]))
            call(0x10368F5A)
            return cpu.mem_read(page, 1)[0]

        for active, descriptor in ((True, active_widget), (False, stock_widget)):
            if not active:
                cpu.mem_write(loader.STATE, struct.pack("<I", loader.READY))
                cpu.mem_unmap(self.relocated_image[0], (len(self.relocated_image[1]) + 4095) & ~4095)
            cpu.mem_write(widget, descriptor)
            lcd_cycle = (0, 1, 2, 3, 5, 4) if active else (0, 1, 2, 3, 4)
            evf_cycle = lcd_cycle[:-1]
            for target, cycle in ((0, lcd_cycle), (2, evf_cycle)):
                cpu.mem_write(shared_setting, bytes(4))
                for current, following in zip(cycle, cycle[1:] + cycle[:1], strict=True):
                    with self.subTest(active=active, output=target, page=current):
                        # Check the other output before each DISP press, and return
                        # with the GUI registration still belonging to that other output.
                        other = 2 - target
                        cpu.mem_write(mode, bytes([other + 1]))
                        self.assertEqual(switch(other), 0 if other == 2 and current == 4 else current)
                        self.assertEqual(switch(target), current)
                        self.assertEqual(cpu.mem_read(shared_setting, 4), struct.pack("<I", current))
                        show_histogram = current == 2 or (active and current == 3)
                        self.assertEqual(call(0x103EBB6C), show_histogram)
                        call(0x1036D57C)
                        self.assertEqual(cpu.mem_read(widget_state + 1, 1)[0], show_histogram)
                        call(0x1037061C)
                        self.assertEqual(cpu.mem_read(page, 1)[0], following)
                        self.assertEqual(cpu.mem_read(shared_setting, 4), struct.pack("<I", following))
                        self.assertEqual(cpu.mem_read(old_evf_setting, 4), struct.pack("<I", 1))

            cpu.mem_write(shared_setting, struct.pack("<I", 4))
            self.assertEqual(switch(2), 0)
            call(0x1037061C)
            self.assertEqual(switch(0), 1)

            for previous, target, initial, following in ((0, 2, 4, 1), (2, 0, 0, 0)):
                cpu.mem_write(shared_setting, struct.pack("<I", 4))
                self.assertEqual(switch(previous), initial)
                # Input can arrive after the physical output changes and before
                # the live-view snapshot has been refreshed for that output.
                call(0x103FED9E, 1 << target)
                call(0x1037061C)
                self.assertEqual(cpu.mem_read(page, 1)[0], following)
                self.assertEqual(switch(previous), following)

            for target in (0, 2):
                # Nikon skips the standalone histogram when live-view
                # settings are disabled. The EVF and LCD take the same step.
                cpu.mem_write(0xA24F1828, bytes(4))
                cpu.mem_write(shared_setting, struct.pack("<I", 1))
                self.assertEqual(switch(target), 1)
                call(0x1037061C)
                self.assertEqual(cpu.mem_read(page, 1)[0], 3)
                self.assertEqual(call(0x103EBB6C), 0)
                call(0x1036D57C)
                self.assertEqual(cpu.mem_read(widget_state + 1, 1)[0], 0)
            cpu.mem_write(0xA24F1828, struct.pack("<I", 1))

        cpu.mem_write(shared_setting, struct.pack("<I", 5))
        self.assertEqual(switch(0), 3)
        self.assertEqual(switch(2), 3)
        self.assertEqual(cpu.mem_read(shared_setting, 4), struct.pack("<I", 5))
        if master:
            cpu.mem_write(pref, bytes(2))
            for mask, prop in ((1, 0x2f15), (4, 0x2f16)):
                cpu.mem_write(output_mask, struct.pack("<I", mask))
                self.assertEqual(call(0x103673AC), prop)
            self.assertEqual(select(0), 3)
            self.assertEqual(select(2), 1)
            cpu.mem_write(shared_setting, struct.pack("<I", 2))
            self.assertEqual(select(0), 2)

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

    def test_a14_uses_default_off_and_saves_both_choices(self):
        menu = self.report["features"]["wide_area_af"]["menu"]
        data = bytearray(default_settings_file())
        old = (4, 0xb1, 0xb75a, 0xc76d, 0xbd62)
        self.run_load(self.app, config=data, changes=old)
        self.assertEqual(self.wide_area_enabled, 0)
        for action, value in (("on", 1), ("off", 0)):
            with self.subTest(action=action):
                self.run_load(self.app, config=data, settings_actions=(int(menu["actions"][action], 16),))
                self.assertEqual(self.wide_area_enabled, value)
                self.run_load(self.app, config=data)
                self.assertEqual(self.wide_area_enabled, value)
                self.assertEqual(self.restored_preferences, old)

    def test_f9_choices_persist_and_keep_the_legacy_af_c_setting(self):
        menu = self.report["features"]["af_on_af_c"]["menu"]
        data = bytearray(default_settings_file())
        self.run_load(self.app, config=data)
        self.assertEqual(self.restored_preferences[3], 0)
        for choice, value in (("on", 0xc76d), ("center", 0xc76e), ("off", 0)):
            with self.subTest(choice=choice):
                self.run_load(self.app, config=data, settings_actions=(int(menu["actions"][choice], 16),))
                self.assertEqual(self.restored_preferences[3], value)
                self.run_load(self.app, config=data)
                self.assertEqual(self.restored_preferences[3], value)

    def test_a14_and_f9_use_native_menu_rendering(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
            UC_ARM_REG_R3, UC_ARM_REG_SP,
        )
        from z7_extensions.features import firmware_menu_z7 as firmware
        from z7_extensions.features import iso_double_click_menu_z7 as menu
        from z7_extensions.features import wide_area_af_z7 as wide

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        delta = self.activate_cached_image(cpu)
        if not delta:
            cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
            cpu.mem_write(MODULE, self.app)
        stop, length, string = 0x20000000, 0x20000004, 0x20000008
        cpu.mem_map(stop, 4096)
        cpu.reg_write(UC_ARM_REG_SP, stop + 0xFF0)
        features = self.report["features"]
        firmware_menu = features.get("firmware_menu")
        f9 = features["af_on_af_c"]["menu"]
        lookup = int(f9["label_lookup"], 16) + delta
        labels = [(wide.TITLE, "宽区域AF侦测"), (menu.AF_LABEL, "自定义AF-ON功能"),
                  (menu.AF_MODE_LABEL, "AF-S切换为AF-C"), (menu.AF_CENTER_LABEL, "切换为中央单点对焦")]
        if firmware_menu:
            labels.extend(((firmware.LABEL, "WonderLantern设置"), (firmware.TITLE, "WonderLantern设置"),
                           (firmware.GRID_LABEL, "取景网格类型"), (firmware.GRID_OFF_LABEL, "关闭"),
                           (firmware.NOTICE_LABEL, "项目声明"),
                           (firmware.NOTICE_MESSAGE, "本软件为开源项目，项目地址"),
                           (firmware.NOTICE_URL_PREFIX, "https://github.com/WonderLantern/"),
                           (firmware.NOTICE_URL_REPO, "Wonder-Lantern-z7"),
                           (firmware.NOTICE_VERSION, "固件版本：v2.1.1-alpha")))
        for resource, expected in labels:
            for register, value in ((UC_ARM_REG_R0, 8), (UC_ARM_REG_R1, resource),
                                    (UC_ARM_REG_R2, string), (UC_ARM_REG_R3, length), (UC_ARM_REG_LR, stop | 1)):
                cpu.reg_write(register, value)
            cpu.emu_start(lookup | 1, stop, count=500)
            size, pointer = struct.unpack("<2I", cpu.mem_read(length, 8))
            self.assertEqual(cpu.mem_read(pointer, size).decode("utf-16-le"), expected)

        descriptor = struct.unpack("<5I", cpu.mem_read(0x10D0B7C0 + wide.BADGE * 20, 20))
        self.assertEqual(descriptor[:4], (256, 458, 0, 0))
        self.assertEqual(cpu.mem_read(descriptor[4], 8), b"\x89PNG\r\n\x1a\n")
        selected = []

        def native(cpu, pc, _, _data):
            if pc == 0x10404CD8:
                selected.append(cpu.reg_read(UC_ARM_REG_R1))
            cpu.reg_write(UC_ARM_REG_R0, 1)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for address in (0x10405F00, 0x10404CD8):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)
        preference = int(f9["preference"], 16) + delta
        for marker in (0xc76d, 0xc76e, 0):
            cpu.mem_write(preference, struct.pack("<I", marker))
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start((int(f9["open"], 16) + delta) | 1, stop, count=500)
        self.assertEqual(selected, f9["control_ids"])

        if not delta:
            cpu.mem_map(loader.STATE & ~4095, 4096)
        cpu.mem_write(loader.STATE, struct.pack("<I", loader.ACTIVE))
        scatter, ram, _, _ = SCATTER
        callbacks = struct.unpack("<I", cpu.mem_read(scatter + 0xA18367FC - ram + 16, 4))[0]
        render = struct.unpack("<I", cpu.mem_read(callbacks + 16, 4))[0]
        if firmware_menu:
            render = (int(firmware_menu["render"], 16) + delta) | 1
        widget, number, status = stop + 0x100, stop + 0x200, stop + 0x300
        resources = []
        control = wide.CONTROL

        def draw(cpu, pc, _, _data):
            first, second = cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)
            result = 0
            if pc == 0x10402B96:
                result = 0 if second == control else -1
            elif pc == 0x103FCF5C:
                result = number if cpu.reg_read(UC_ARM_REG_R2) == 3 else status
            elif pc == 0x103FB344:
                resources.append((first, second))
            cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for address in (0x104ECF14, 0x10402B96, 0x103FCF5C, 0x103FB344, 0x103FB314):
            cpu.hook_add(UC_HOOK_CODE, draw, begin=address, end=address)

        def render_row():
            resources.clear()
            cpu.reg_write(UC_ARM_REG_R0, widget)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(render, stop, count=1000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)

        render_row()
        if firmware_menu:
            bitmap_first = firmware_menu["bitmap_first"]
            self.assertEqual(resources, [(number, bitmap_first + 5), (status, 0xD1)])
            self.assertEqual(struct.unpack("<I", cpu.mem_read(number + 0x38, 4))[0], 0x1C)
        else:
            self.assertEqual(resources, [(number, wide.BADGE), (status, 0xD1)])
            self.assertEqual(struct.unpack("<I", cpu.mem_read(number + 0x38, 4))[0], wide.GROUP_STYLE)
        control = menu.AF_CONTROL
        for marker, resource in ((0xc76d, 0xD7), (0xc76e, 0xD7), (0, 0xD1)):
            cpu.mem_write(preference, struct.pack("<I", marker))
            render_row()
            badge = bitmap_first + 4 if firmware_menu else menu.AF_BADGE
            if firmware_menu:
                badge += len(firmware_menu["rows"]) if marker else 0
            self.assertEqual(resources, [(number, badge), (status, resource)])

    def test_f9_center_uses_the_native_point_and_restores_the_previous_area(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R5, UC_ARM_REG_SP,
        )
        from z7_extensions.features import af_on_af_c_z7 as af

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(af.STATE & ~4095, 4096)
        cpu.mem_map(loader.STATE & ~4095, 4096)
        delta = self.activate_cached_image(cpu, state_mapped=True)
        if not delta:
            cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
            cpu.mem_write(MODULE, self.app)
        cpu.mem_write(loader.STATE, struct.pack("<I", loader.ACTIVE))
        stop, report = 0x20000000, 0x20000100
        cpu.mem_map(stop, 4096)
        cpu.reg_write(UC_ARM_REG_SP, stop + 0xFF0)
        feature = self.report["features"]["af_on_af_c"]
        cpu.mem_write(int(feature["menu"]["preference"], 16) + delta, struct.pack("<I", af.CENTER_MARKER))
        properties = {af.FOCUS_AREA: 6}
        events = []
        movie = 0
        fail_restore = False

        def native(cpu, pc, _, _data):
            property_id = cpu.reg_read(UC_ARM_REG_R0)
            result = 0
            if pc == 0x104065A4:
                result = properties[property_id]
            elif pc == 0x104065B0:
                value = cpu.reg_read(UC_ARM_REG_R1)
                events.append(value)
                if not (fail_restore and value == 6):
                    properties[property_id] = value
                    result = 1
            elif pc == 0x103EAE66:
                events.append("center")
            elif pc == 0x1015BA56:
                result = movie
            cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for address in (0x10406238, 0x1015BA56, 0x104065A4, 0x104065B0, 0x103EAE66):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        def button(held, pressed):
            cpu.mem_write(report + af.AF_ON_HELD, struct.pack("<I", af.AF_ON_MASK if held else 0))
            cpu.mem_write(report + af.AF_ON_PRESSED, struct.pack("<I", af.AF_ON_MASK if pressed else 0))
            cpu.reg_write(UC_ARM_REG_R0, report)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start((int(feature["handler"], 16) + delta) | 1, stop, count=500)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)

        def move(command):
            cpu.mem_write(report + 0x38, bytes([command]))
            cpu.reg_write(UC_ARM_REG_R5, report)
            cpu.emu_start(0x101674C9, 0x101674D2, count=100)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x101674D2)
            return cpu.reg_read(UC_ARM_REG_R0)

        for mode in (af.AF_S, af.AF_C):
            properties[af.FOCUS_MODE] = mode
            events.clear()
            button(True, True)
            button(True, False)
            self.assertEqual(events, [af.SINGLE_POINT, "center"])
            self.assertEqual(properties[af.FOCUS_AREA], af.SINGLE_POINT)
            self.assertEqual([move(command) for command in (0, 2, 3, 4)], [0, 4, 4, 4])
            fail_restore = True
            button(False, False)
            self.assertEqual(move(3), 3)
            self.assertEqual(properties[af.FOCUS_AREA], af.SINGLE_POINT)
            fail_restore = False
            button(False, False)
            self.assertEqual(properties[af.FOCUS_AREA], 6)
        properties[af.FOCUS_MODE] = af.AF_S
        properties[af.FOCUS_AREA] = 0  # Stock pinpoint AF.
        events.clear()
        button(True, True)
        self.assertEqual(events, [af.SINGLE_POINT, "center"])
        button(False, False)
        self.assertEqual(properties[af.FOCUS_AREA], 0)

        events.clear()
        movie = 1
        button(True, True)
        self.assertEqual(events, [])

    def test_a14_guards_every_wide_area_hook(self):
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
        from unicorn.arm_const import (
            UC_ARM_REG_CPSR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R5, UC_ARM_REG_SP,
        )
        from z7_extensions.features import wide_area_af_z7 as wide

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(loader.STATE & ~4095, 4096)
        delta = self.activate_cached_image(cpu, state_mapped=True)
        if not delta:
            cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
            cpu.mem_write(MODULE, self.app)
        cpu.mem_map(0x20000000, 4096)
        feature = self.report["features"]["wide_area_af"]
        preference = int(feature["menu"]["preference"], 16) + delta
        decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        for state, toggle, enter_card in ((loader.READY, 1, False),
                                          (loader.ACTIVE, 0, False),
                                          (loader.ACTIVE, 1, True)):
            cpu.mem_write(loader.STATE, struct.pack("<I", state))
            cpu.mem_write(preference, struct.pack("<I", toggle))
            for name, site, _ in wide.SITES:
                with self.subTest(state=state, toggle=toggle, hook=name):
                    entry = int(feature["functions"][name], 16) + delta
                    veneer = int(self.report["loader_functions"][f"dispatch_{site:08x}"], 16)
                    # Locate the inactive/off path at the stock APSR restore.
                    ops = decoder.disasm(cpu.mem_read(veneer, 120), veneer)
                    restore = [op for op in ops if op.mnemonic == "msr"][:2]
                    self.assertEqual(len(restore), 2)
                    stock_path = restore[1].address
                    end = entry if enter_card else stock_path
                    cpu.reg_write(UC_ARM_REG_SP, 0x20000FF0)
                    status = cpu.reg_read(UC_ARM_REG_CPSR)
                    cpu.reg_write(UC_ARM_REG_CPSR, (status & 0x0FFFFFFF) | 0xA0000000)
                    cpu.emu_start(site | 1, end, count=100)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
                    if enter_card:
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), 0x20000FF0)
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_CPSR) >> 28, 0xA)

        # This native branch is reached only after the frame has selected animal a4.
        cv_state = 0xA255B0C4
        cv_enabled = cv_state + 0xF6C
        cpu.mem_map(cv_enabled & ~4095, 4096)
        for toggle, area, detector_ready, end in (
            (0, 4, 1, 0x10073D02), (0, 6, 1, 0x10073D1E),
            (1, 4, 0, 0x10073D02), (1, 4, 1, 0x10073D1E),
        ):
            with self.subTest(toggle=toggle, area=area, detector_ready=detector_ready):
                cpu.mem_write(preference, struct.pack("<I", toggle))
                cpu.mem_write(cv_enabled, struct.pack("<I", detector_ready))
                cpu.reg_write(UC_ARM_REG_R0, area)
                cpu.reg_write(UC_ARM_REG_R5, cv_state)
                cpu.reg_write(UC_ARM_REG_SP, 0x20000FF0)
                cpu.emu_start(0x10073CFF, end, count=100)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), 0x20000FF0)

    def test_fx_image_area_publishes_capable_and_restores_stock(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4,
            UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_SP,
        )
        from z7_extensions.features import fx_image_area_z7 as fx

        feature = self.report["features"].get("fx_image_area")
        if feature is None:
            self.skipTest("build without --fx-image-area")

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(loader.STATE & ~4095, 4096)
        delta = self.activate_cached_image(cpu, state_mapped=True)
        if not delta:
            cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
            cpu.mem_write(MODULE, self.app)
        cpu.mem_map(0x20000000, 0x11000)
        cell = 0x21000000
        cpu.mem_map(cell, 4096)
        end, frame = 0x20000000, 0x20000020
        published = []

        def native(uc, address, size, _):
            self.assertEqual(address, fx.PUBLISH)
            published.append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, native, begin=fx.PUBLISH, end=fx.PUBLISH)
        # Without the module the resident dispatch replays the stock window and
        # publishes the DX-lens value; with the module every lens stays FX-capable.
        for state, value in ((loader.READY, 0), (loader.ACTIVE, 1)):
            with self.subTest(state=state):
                published.clear()
                cpu.mem_write(loader.STATE, struct.pack("<I", state))
                # The stock epilogue at the resume point pops {r2-r8, pc}.
                cpu.mem_write(frame, struct.pack("<8I", 0x11, 0x12, 0x13, 0x14,
                                                 0x15, 0x16, 0x17, end | 1))
                cpu.reg_write(UC_ARM_REG_SP, frame)
                cpu.reg_write(UC_ARM_REG_LR, end | 1)
                cpu.reg_write(UC_ARM_REG_R4, fx.PROPERTY)
                cpu.reg_write(UC_ARM_REG_R7, 0)  # stock would publish the DX value
                cpu.reg_write(UC_ARM_REG_R8, cell)
                cpu.reg_write(UC_ARM_REG_R6, 0x5A)
                cpu.emu_start(fx.SITE | 1, end, count=256)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), frame + 32)
                self.assertEqual(published, [(fx.PROPERTY, value)])
                self.assertEqual(cpu.mem_read(cell, 4), struct.pack("<I", fx.PROPERTY))
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 0x5A)

    def test_wide_area_subjects_use_stock_focus_box_rendering(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
            UC_ARM_REG_SP,
        )

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        stop, stack = 0x20000000, 0x2000FFF0
        source, scatter, length, _ = SCATTER
        for address, size in (
            (BASE, 0x2000000), (stop, 0x10000),
            (scatter, (length + 4095) & ~4095), (0xA1F96000, 0x5000),
            (0xA2363000, 0x1000), (0xA2367000, 0x5000), (0xA2382000, 0x1000),
            (0xA24F1000, 0x1000), (0xA24F3000, 0x1000),
        ):
            cpu.mem_map(address, size)
        cpu.mem_write(BASE, self.main)
        cpu.mem_write(scatter, self.main[source - BASE:source - BASE + length])
        delta = self.activate_cached_image(cpu, state_mapped=True)
        if not delta:
            cpu.mem_map(MODULE, 0x10000)
            cpu.mem_write(MODULE, self.app)

        def put(address, fmt, *values):
            cpu.mem_write(address, struct.pack("<" + fmt, *values))

        def read(address, fmt):
            fmt = "<" + fmt
            return struct.unpack(fmt, cpu.mem_read(address, struct.calcsize(fmt)))

        args = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)
        frame, frame_state, callbacks = 0x20001000, 0x20002000, 0x20007000
        af_area, a4_mode, detector = 0xA24F3D60, 0xA24F1784, 0xA236960C
        native_display, visible_overlay = 0xA181B7D8, 0xA1F97604
        pref = int(self.report["features"]["wide_area_af"]["menu"]["preference"], 16) + delta
        events, boxes, strokes, retained = [], [], [], []

        def submit(_context, _screen, style):
            entries, count = read(style + 0x14, "IH")
            strokes.append(tuple(read(entries + 16 * index, "H2x4hI") for index in range(count)))
            return 1

        def ignore(*_):
            return 0

        native = dict.fromkeys((
            0x10170944, 0x1017093E, 0x1017095A, 0x10170BE8,  # RTOS
            0x101681F8, 0x10169D40,  # Use the shared detector result
            0x101F50CC, 0x10436EC6, 0x10436ECC, 0x10401AAC,
        ), ignore)
        native.update({
            0x1016468A: lambda prop, *_: read(af_area, "I")[0] if prop == 0x1400 else 0,
            0x102C77C8: lambda *_: 1,
            0x104065A4: lambda prop, *_: int(prop == 0x100E),
            0x101F50E6: lambda *_: 500,
            0x10464528: lambda *_: callbacks + 0x10,
            callbacks: lambda event, packet, _: events.append((event, packet)) or 0,
            callbacks + 4: submit,
            0x103FB98C: ignore, 0x103FBB14: ignore, 0x103FBB1C: ignore, 0x103FBB20: ignore,
            0x103FB938: lambda *_: 1,
            0x103FCB86: ignore, 0x103FB7DC: lambda *_: 1, 0x103FACB2: ignore,
            0x10434424: ignore,
            0x103FB988: lambda target, row, _: retained.append((target, read(row, "II4hHH"))) or 1,
        })

        def stub(machine, address, _size, _data):
            value = native[address](*(machine.reg_read(reg) for reg in args))
            machine.reg_write(UC_ARM_REG_R0, value)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        for address in native:
            cpu.hook_add(UC_HOOK_CODE, stub, begin=address, end=address)

        def capture_submit(machine, *_):
            context, target, style = (machine.reg_read(reg) for reg in args)
            submit(context, target, style)

        cpu.hook_add(UC_HOOK_CODE, capture_submit, begin=0x10523D26, end=0x10523D26)

        def capture_box(machine, _address, _size, _data):
            _, rectangle, style = (machine.reg_read(reg) for reg in args)
            boxes.append((read(style, "B")[0], read(rectangle, "4hB")))

        cpu.hook_add(UC_HOOK_CODE, capture_box, begin=0x10523C9C, end=0x10523C9C)

        def call(address, *values):
            for reg, value in zip(args, values):
                cpu.reg_write(reg, value)
            cpu.reg_write(UC_ARM_REG_SP, stack)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(address | 1, stop, count=50000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), stack)

        put(loader.STATE, "I", loader.ACTIVE)
        put(0xA18B6108, "I", callbacks | 1)
        put(callbacks + 0x14, "2I", 0x10523C9D, (callbacks + 4) | 1)
        cpu.mem_write(callbacks + 0x24, bytes(cpu.mem_read(0xA181B9A8, 24)))
        call(0x10488948, visible_overlay)
        put(native_display, "B", 2)
        put(native_display + 0x28, "I", 1)

        first, moved, outside = (90, 90, 140, 140), (100, 115, 145, 156), (400, 300, 510, 380)

        def render(area, a4, status, subject=first, *, toggle=1, count=1, focus=0, focus_result=0, next_a4=None,
                   roi=(15, 20, 250, 200), fixed_area=1, display=1, native_submit=False):
            put(callbacks + 0x18, "I", 0x10523D27 if native_submit else (callbacks + 4) | 1)
            put(pref, "I", toggle)
            put(native_display + 0x28, "I", display)
            put(af_area, "I", area)
            put(a4_mode, "I", a4)
            put(frame + 0x130, "I", frame_state)
            put(frame_state + 0x20, "2B", area, int(bool(focus)))
            put(frame_state + 0x28, "B", focus_result)
            put(frame_state + 0x38, "B", a4)
            put(frame_state + 0x3C, "2I", fixed_area, focus)
            put(frame_state + 0x58, "I", int(bool(focus)))
            put(frame_state + 0x76, "2H", 640, 480)
            put(frame_state + 0x8C, "4h", 0, 0, 640, 480)
            put(frame_state + 0x96, "2H", 640, 480)
            put(frame_state + 0xAC, "4h", 0, 0, 640, 480)
            put(frame_state + 0xC8, "2H4h", 640, 480, 0, 0, 640, 480)
            put(frame_state + 0xE0, "2H4h", 640, 480, *roi)
            put(frame_state + 0x3F4, "2H4h", 640, 480, 0, 0, 640, 480)
            put(0xA23675E4, "2H", 640, 480)
            put(detector + 0x20, "2B", 0, status)
            put(detector + 0x2C, "I", count)
            put(detector + 0x38, "4h", *subject)
            call(0x1016B160, frame)
            event, packet = events.pop()
            self.assertEqual(event, 0x04370001)
            if next_a4 is not None:
                put(a4_mode, "I", next_a4)
            call(0x1036619E, event, packet)
            self.assertEqual(read(packet + 0x44, "B"), (area,))
            self.assertEqual(read(af_area, "I"), (area,))
            self.assertEqual(len(boxes), 1)
            self.assertEqual(len(strokes), 1)
            return boxes.pop(), strokes.pop()

        ordinary, ordinary_strokes = render(4, 2, 1, toggle=0, count=0)
        self.assertEqual(ordinary[0], 1)
        # The fixed-area display draws a center marker and four outline strokes.
        self.assertEqual(len(ordinary_strokes), 5)

        def outline_box(strokes, color=1):
            edges = strokes[-4:]
            x = min(edge[1] for edge in edges)
            y = min(edge[2] for edge in edges)
            width = max(edge[1] + edge[3] for edge in edges) - x
            height = max(edge[2] + edge[4] for edge in edges) - y
            return ((2, x, y, width, height, color),)

        outline = outline_box(ordinary_strokes)
        for a4, status, style in ((2, 1, 3), (1, 1, 3), (3, 2, 4)):
            with self.subTest(a4=a4):
                expected, native_strokes = render(6, a4, status, toggle=0)
                self.assertEqual(expected[0], style)
                self.assertEqual(expected[1][-1], 2)
                self.assertTrue(all(expected[1][2:4]))
                self.assertEqual(render(4, a4, status), (expected, native_strokes + outline))
                self.assertEqual(render(6, a4, status), (expected, native_strokes))
        moved_box, moved_strokes = render(4, 2, 1, moved)
        self.assertNotEqual(moved_box, render(4, 2, 1, first)[0])
        self.assertEqual(moved_strokes[-1:], outline)
        focused, focused_strokes = render(6, 2, 1, toggle=0, focus=1)
        self.assertEqual(focused[1][-1], 3)
        self.assertEqual(render(4, 2, 1, focus=1), (focused, focused_strokes + outline))
        self.assertEqual(render(4, 2, 1, focus_result=2)[1][-1:], outline)
        self.assertEqual(render(4, 2, 1, focus=1, focus_result=1)[1][-1:], outline)
        self.assertEqual(render(4, 2, 1, focus=1, focus_result=2)[1][-1:],
                         outline_box(ordinary_strokes, color=2))

        for fixed_area in (0, 1):
            roi = (65, 70, 295, 240)
            _, repositioned = render(4, 2, 1, toggle=0, count=0, roi=roi, fixed_area=fixed_area)
            expected, subject_strokes = render(6, 2, 1, toggle=0)
            self.assertNotEqual(outline_box(repositioned), outline)
            self.assertEqual(render(4, 2, 1, roi=roi, fixed_area=fixed_area),
                             (expected, subject_strokes + outline_box(repositioned)))

        for display in (2, 4):
            with self.subTest(display=display):
                expected, subject_strokes = render(6, 2, 1, toggle=0, display=display)
                _, display_outline = render(4, 2, 1, toggle=0, count=0, display=display)
                self.assertEqual(render(4, 2, 1, display=display),
                                 (expected, subject_strokes + outline_box(display_outline)))

        for options in ({"subject": outside}, {"count": 0}, {"subject": (90, 90, 90, 140)},
                        {"next_a4": 0}, {"next_a4": 1}):
            with self.subTest(options=options):
                self.assertEqual(render(4, 2, 1, **options), (ordinary, ordinary_strokes))
        self.assertEqual(render(4, 0, 1, count=0), (ordinary, ordinary_strokes))

        # Continue through the native retained-line submitter. With width zero
        # the inner and outer rectangles coincide when the line is composed.
        render(4, 2, 1, native_submit=True)
        width, x, y, w, h, color = outline[0]
        self.assertEqual(retained[-1], (1, (1, 1, x & ~1, y & ~1, (x + w) & ~1,
                                           (y + h) & ~1, width, color)))
        self.assertEqual(read(0x10637114, "II"), (0xFF0000FF, 0x00FF00FF))
        for focus, result, expected_color in ((1, 2, 2), (0, 0, 1)):
            retained.clear()
            render(4, 2, 1, focus=focus, focus_result=result, native_submit=True)
            self.assertEqual(retained[-1][1][-2:], (width, expected_color))

    def test_missing_or_corrupt_settings_uses_defaults_without_writing(self):
        for data in (None, bytearray(32), bytearray(default_settings_file() + b"extra")):
            with self.subTest(data=data):
                before = bytes(data) if data is not None else None
                self.run_load(self.app, config=data)
                default = int("firmware_menu" in self.report["features"])
                self.assertEqual(self.restored_preferences, (default, 0, 0, 0, 0))
                if data is not None:
                    self.run_load(self.app, config=data, changes=(2, 0xb2, 0, 0, 0))
                    self.assertEqual(data, before)

    def test_auto_retries_and_stops_when_active(self):
        state, _, _, calls = self.run_load(self.app, auto_times=(100, 599, 600, 1200), fail_app_attempts=1)
        self.assertEqual(state, loader.ACTIVE)
        expected = ["open", "open", "read", "close"]
        if self.report["abi"] == 6:
            expected.append("allocate")
        self.assertEqual(calls, expected)
        state, _, _, calls = self.run_load(None, auto_times=tuple(range(0, 6000, 500)))
        self.assertEqual(state, loader.READY)
        self.assertEqual(calls, ["open"] * loader.AUTO_ATTEMPTS)

    def test_valid_module_publishes_data(self):
        state, grid, custom, calls = self.run_load(self.app)
        self.assertEqual(state, loader.ACTIVE)
        expected = ["open", "read", "close"]
        delta = 0
        if self.report["abi"] == 6:
            expected.append("allocate")
            delta = self.relocated_image[0] - MODULE
        if "firmware_menu" in self.report["features"]:
            self.assertEqual((grid, custom), (0xA1871E08, 0x80033))
            self.assertEqual(self.category_count, 0x80009)
        else:
            self.assertEqual(grid, int(self.report["features"]["grid"]["metadata"], 16) + delta)
            self.assertEqual(custom, 0x00080038)
        self.assertEqual(calls, expected)

    def test_firmware_menu_grid_choices_survive_reload(self):
        if "firmware_menu" not in self.report["features"]:
            self.skipTest("requires the ABI 6 firmware settings category")
        grid = self.report["features"]["grid"]
        data = bytearray(default_settings_file())
        self.run_load(self.app, config=data)
        self.assertEqual(self.restored_preferences[0], 1)
        for action, expected in (("thirds", 2), ("center", 4), ("off", 0), ("fourths", 1)):
            with self.subTest(action=action):
                self.run_load(self.app, config=data, settings_actions=(int(grid["functions"][action], 16),))
                self.run_load(self.app, config=data)
                self.assertEqual(self.restored_preferences[0], expected)

    def test_resident_notice_resolves_without_a_card_module(self):
        feature = self.report["features"].get("firmware_menu")
        if not feature:
            self.skipTest("requires the ABI 6 firmware settings category")
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        for address in (loader.STATE & ~4095, WORKSPACE & ~4095, 0x20000000):
            cpu.mem_map(address, 4096)
        cpu.mem_write(loader.STATE, struct.pack("<I", loader.READY))
        stop = 0x20000000
        objects = iter((stop + 0x100, stop + 0x200, stop + 0x300))

        def allocate(cpu, _pc, _size, _data):
            self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 44)
            cpu.reg_write(UC_ARM_REG_R0, next(objects))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, allocate, begin=loader.ALLOCATE, end=loader.ALLOCATE)
        master = self.report["features"].get("master_switch")
        pages = [(feature["page"], 2 if master else 1),
                 (feature["notice_page"], 6 if self.report["abi"] >= 7 else 5)]
        if master:
            pages.append((master["page"], 2))
        for page, rows in pages:
            with self.subTest(page=page):
                cpu.reg_write(UC_ARM_REG_SP, stop + 0xFF0)
                cpu.reg_write(UC_ARM_REG_LR, stop | 1)
                cpu.reg_write(UC_ARM_REG_R0, 2)
                cpu.reg_write(UC_ARM_REG_R1, page)
                cpu.emu_start(0x103FCCC3, stop, count=500)
                obj = struct.unpack("<11I", cpu.mem_read(cpu.reg_read(UC_ARM_REG_R0), 44))
                self.assertEqual(obj[0], page << 16 | 2)
                self.assertTrue(BASE <= obj[10] < BASE + len(self.main))
                meta = struct.unpack("<7I", cpu.mem_read(obj[10], 28))
                self.assertEqual(meta[5] & 0xFFFF, rows)

    def test_firmware_menu_badges_resolve_through_the_native_atlas_reader(self):
        feature = self.report["features"].get("firmware_menu")
        if not feature or "bitmap_first" not in feature:
            self.skipTest("requires card-owned firmware menu bitmaps")
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        self.activate_cached_image(cpu)
        atlas = 0x10D0B7C0
        first = feature["bitmap_first"]
        cpu.mem_map(0xA180F000, 4096)
        cpu.mem_write(0xA180F1AC + 0x18, struct.pack("<I", first))
        cpu.mem_write(0xA180F1AC + 0x28, struct.pack("<I", atlas))
        stop, resource, descriptor = 0x20000000, 0x20000004, 0x20000008
        cpu.mem_map(stop, 4096)
        cpu.reg_write(UC_ARM_REG_SP, stop + 0xFF0)
        seen = set()
        # Photo AF appends AF/control icons and the separate shooting status masks.
        count = 3 + 2 * len(feature["rows"])
        af = self.report["features"].get("photo_subject_af")
        extra = 5 + len(af.get("live_icons", ())) if af else 0
        release = self.report["features"].get("burst_hpp")
        variants = (release["icons"][4], release["outline"]) if release else ()
        area = self.report["features"].get("xpan_native")
        if area:
            variants += tuple(area["icons"] + area["wheel_icons"][5:])
        self.assertEqual(feature["bitmap_count"], count + extra + len(variants))
        for index in (0x593, *range(feature["category_bitmap"], first + count), *variants):
            with self.subTest(resource=index):
                cpu.mem_write(resource, struct.pack("<I", index))
                cpu.reg_write(UC_ARM_REG_R0, resource)
                cpu.reg_write(UC_ARM_REG_R1, descriptor)
                cpu.reg_write(UC_ARM_REG_LR, stop | 1)
                cpu.emu_start(0x104BD2F7, stop, count=512)
                flags, size, _, _, address = struct.unpack("<5I", cpu.mem_read(descriptor, 20))
                self.assertEqual(flags, 0x100)
                if feature["category_bitmap"] <= index < first:
                    self.assertTrue(BASE <= address < BASE + len(self.main))
                png = bytes(cpu.mem_read(address, size))
                self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
                grid_first = feature["grid_bitmap_first"]
                width = 72 if index >= grid_first else 36
                shape = (width, 36)
                if area and index in area["icons"]:
                    shape = (36, 36)
                elif area and index in area["wheel_icons"][5:]:
                    shape = (36, 32)
                elif index in variants:
                    shape = (64, 32) if index == variants[0] else (68, 36)
                self.assertEqual(struct.unpack_from(">IIBB", png, 16), (*shape, 8, 0))
                seen.add(png)
                if index == feature["category_bitmap"]:
                    self.assertLess(address, BASE + len(self.main))
        resident_count = first - feature["category_bitmap"]
        self.assertEqual(len(seen), 1 + resident_count + count + len(variants))

    def test_firmware_settings_show_native_status_and_star_only_when_changed(self):
        feature = self.report["features"].get("firmware_menu")
        if not feature:
            self.skipTest("requires the ABI 6 firmware settings category")
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
        from unicorn.arm_const import UC_ARM_REG_R2, UC_ARM_REG_SP

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        delta = self.activate_cached_image(cpu)
        stop, page, widgets = 0x20000000, 0x20000100, 0x20000200
        cpu.mem_map(stop, 4096)
        positions = {int(control): row for control, row in feature["rows"].items()}
        rows = len(positions)
        resources = {}

        def widgets_for_row(row, slot):
            return widgets + (row * 2 + (slot == 3)) * 64

        def native(cpu, pc, _size, _data):
            r0, r1, r2 = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
            if pc == 0x10402B96:
                result = positions[r1]
            elif pc == 0x103FCF5C:
                self.assertIn(r2, (0, 3))
                result = widgets_for_row(r1, r2)
            elif pc == 0x103FB344:
                resources[r0] = r1
                result = 0
            elif pc == 0x103FB314:
                result = 1
            else:
                return
            cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for address in (0x10402B96, 0x103FCF5C, 0x103FB344, 0x103FB314):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)
        settings = int(self.report["features"]["card_settings"]["grid"], 16) + delta
        start = int(feature["render"], 16) + delta
        first = feature["bitmap_first"]
        grid = feature["grid_bitmap_first"]
        for preferences, right, changed_rows in (
            ((1, 0, 0, 0, 0, 0), (grid, 0xD7, 0xD1, 0xD1, 0xD1, 0xD1), ()),
            ((4, 0xB1, 0xB75A, 0xC76E, 0xBD62, 1), (grid+2, 0xD7, 0xD2, 0xD2, 0xD7, 0xD2), range(1, 7)),
            ((2, 0xB2, 0, 0, 0, 0), (grid+1, 0xD1, 0xD1, 0xD1, 0xD1, 0xD1), (1, 2)),
            ((0, 0, 0, 0xC76D, 0, 0), (0xD1, 0xD7, 0xD1, 0xD1, 0xD7, 0xD1), (1, 5)),
        ):
            with self.subTest(preferences=preferences):
                *ordered, wide = preferences
                cpu.mem_write(settings, struct.pack("<10I", *ordered, 0, 0, 0, 0, wide))
                resources.clear()
                cpu.reg_write(UC_ARM_REG_SP, stop + 0xFF0)
                cpu.reg_write(UC_ARM_REG_LR, stop | 1)
                cpu.reg_write(UC_ARM_REG_R0, page)
                cpu.emu_start(start | 1, stop, count=1200)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
                self.assertNotIn(widgets_for_row(0, 0), resources)
                self.assertNotIn(widgets_for_row(0, 3), resources)
                for row, status in enumerate(right, start=1):
                    self.assertEqual(resources[widgets_for_row(row, 0)], status)
                    self.assertEqual(resources[widgets_for_row(row, 3)], first + row - 1 + rows * (row in changed_rows))

    def test_firmware_grid_off_uses_the_native_clear_path(self):
        if "firmware_menu" not in self.report["features"]:
            self.skipTest("requires the ABI 6 firmware settings category")
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R9, UC_ARM_REG_SP

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        delta = self.activate_cached_image(cpu)
        stack = 0x20000000
        cpu.mem_map(stack, 4096)
        grid = int(self.report["features"]["card_settings"]["grid"], 16) + delta
        for choice, native_draw, draw in ((0, 1, 0), (1, 1, 1), (2, 0, 0), (4, 1, 1)):
            with self.subTest(choice=choice, native_draw=native_draw):
                cpu.mem_write(grid, struct.pack("<I", choice))
                cpu.reg_write(UC_ARM_REG_R0, native_draw)
                cpu.reg_write(UC_ARM_REG_SP, stack + 0xFF0)
                cpu.emu_start(0x10377061, 0x10377068, count=100)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x10377068)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R9), draw)

    def test_same_loader_accepts_two_compatible_module_payloads(self):
        payload_size, = struct.unpack_from("<I", self.app, 8)
        payload_end = 64 + payload_size
        updated = bytearray(self.app[:payload_end] + bytes(4) + self.app[payload_end:-32])
        struct.pack_into("<I", updated, 8, payload_size + 4)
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
                self.assertEqual(self.category_count, 0x80009 if "firmware_menu" in self.report["features"] else 0x80008)
                self.assertEqual(calls, ["open", "read", "close"] if content else ["open"])

    def test_native_preflight_failure_is_atomic(self):
        state, grid, custom, _ = self.run_load(self.app, bad_ram=True)
        self.assertEqual((state, grid, custom), (loader.READY, 0xA1871E08, 0))

    def test_f10_handler_in_loaded_binary(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0
        from z7_extensions.features import menu_joystick_z7 as joy
        from z7_extensions.platform.z7_380 import I_MENU_STATE, SHOOTING_UI_STATE

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        delta = self.activate_cached_image(cpu)
        if not delta:
            cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
            cpu.mem_write(MODULE, self.app)
        for address in (joy.PREFERENCE, joy.MENU_STACK, joy.PLAYBACK_ACTIVE, SHOOTING_UI_STATE):
            cpu.mem_map(address & ~4095, 4096)
        box = 0x20000000
        cpu.mem_map(box, 4096)
        report, navigation, item = box, box + 0x80, box + 0x100
        finish = box + 0x200
        cpu.mem_write(joy.MENU_STACK, struct.pack("<I", navigation))
        cpu.mem_write(navigation + 8, struct.pack("<II", 1, item))
        cpu.mem_write(item, struct.pack("<I", item + 4))
        joystick = self.report["features"]["menu_joystick"]
        preference = int(joystick["menu"]["preference"], 16) + delta
        entry = int(joystick["handler"], 16) + delta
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
            (True, 0, 0, combined, combined),
            (False, playback, 1, combined, combined),
        ]
        cases.extend((True, playback, 1, (0, 0, direction), (direction, 0, 0))
                     for direction in (0x10, 0x20, 0x40, 0x80))
        i_menu_cases = [
            (True, 0, 0, combined, (0x40, 1, 0)),
            (True, 0, 0, (0, 1, center), (0, 1, 0)),
            (True, 0, 0, (0, 0, 0), (0, 0, 0)),
            (False, 0, 0, combined, combined),
        ]
        i_menu_cases.extend((True, 0, 0, (0, 0, direction), (direction, 0, 0))
                            for direction in (0x10, 0x20, 0x40, 0x80))
        for ui_state, group in ((9, cases), (I_MENU_STATE, i_menu_cases)):
            for enabled, page, phase, original, expected in group:
                with self.subTest(ui_state=ui_state, enabled=enabled, page=hex(page), phase=phase,
                                  original=original):
                    cpu.mem_write(SHOOTING_UI_STATE, bytes([ui_state]))
                    cpu.mem_write(navigation + 8, struct.pack("<I", int(bool(page))))
                    cpu.mem_write(preference, struct.pack("<H", joy.ON_MARKER if enabled else 0))
                    cpu.mem_write(item + 4, struct.pack("<I", page))
                    cpu.mem_write(joy.PLAYBACK_ACTIVE, bytes([phase]))
                    cpu.mem_write(report, struct.pack("<III", *original))
                    cpu.reg_write(UC_ARM_REG_R0, report)
                    cpu.reg_write(UC_ARM_REG_LR, finish | 1)
                    cpu.emu_start(entry | 1, finish, count=512)
                    self.assertEqual(struct.unpack("<III", cpu.mem_read(report, 12)), expected)
