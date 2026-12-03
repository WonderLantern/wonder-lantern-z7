"""Exercise the built loader and card features in ARM."""

import hashlib
import json
import os
from pathlib import Path
import struct
import unittest

from z7_extensions import card_loader as loader
from z7_extensions.card_plan import MAX_FILE, MODULE, WORKSPACE, default_settings_file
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
        self.wide_area_enabled = word(int(self.report["features"]["wide_area_af"]["menu"]["preference"], 16))
        return word(loader.STATE), word(0xA1836FB4), word(0xA18719FC), calls

    def horizon_frames(self, state, *, evf=False):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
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
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), framebuffer)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R1), 0x4B0000)
            if pc == dirty:
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), widget)
            if pc == read_pose:
                cpu.mem_write(cpu.reg_read(UC_ARM_REG_R0), angles)
            if pc in results:
                cpu.reg_write(UC_ARM_REG_R0, results[pc])
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        update_other_widgets = 0x102F5750
        for address in (size, sync, buffer, read_pose, read_direction, cacheable, clean, dirty, update_other_widgets):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        end = scratch + 0x100

        def execute(entry):
            cpu.reg_write(UC_ARM_REG_LR, end | 1)
            cpu.reg_write(UC_ARM_REG_SP, stack)
            cpu.reg_write(UC_ARM_REG_R0, scratch if evf else widget)
            # A 1280x960 full-surface scan would exceed the EVF budget.
            cpu.emu_start(entry | 1, end, count=3_000_000 if evf else 8_000_000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), stack)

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
            self.assertEqual(calls, setup + [read_pose, read_direction, sync, buffer] + publish + [dirty])
            self.assertEqual(cpu.mem_read(hud, 4), hud_pixel)
            frames.append(bytes(cpu.mem_read(framebuffer, frame_size)))

        angles = struct.pack("<3i", 0, 0, 0)
        execute(0x104663A2)
        self.assertNotEqual(cpu.mem_read(framebuffer, frame_size), blank)
        calls.clear()
        execute(0x10465C34)
        self.assertEqual(calls, setup + [sync, buffer] + publish)
        self.assertEqual(cpu.mem_read(framebuffer, frame_size), blank)

        cpu.mem_write(0xA201D65A, b"\x01")
        calls.clear()
        execute(0x104663A2)
        self.assertEqual(calls, setup + [dirty])
        self.assertEqual(cpu.mem_read(framebuffer, frame_size), blank)
        return frames, blank

    def test_horizon_draws_and_clears_without_module_memory(self):
        # Leaving the card memory unmapped also catches accidental dependency on
        # its renderer after the loader has entered the ACTIVE state.
        frames, blank = self.horizon_frames(loader.READY)
        self.assertEqual(self.horizon_frames(loader.ACTIVE), (frames, blank))
        self.assertEqual(len(set(frames[:3])), 3)
        self.assertTrue(all(frame != blank for frame in frames[:3]))
        self.assertEqual(frames[3], blank)

    def test_evf_uses_native_primary_canvas_at_viewfinder_resolution(self):
        evf, _ = self.horizon_frames(loader.READY, evf=True)
        lcd, _ = self.horizon_frames(loader.READY)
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

        counts = [0] * 256
        counts[0], counts[3], counts[255] = 40, 1, 200
        cpu.mem_write(0xA201DF88, struct.pack("<256I", *counts))
        draws, published = [], []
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
            else:
                published.append(first)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for address in (0x10170AD4, 0x103EA09E, 0x102F14C2, 0x102F7AD0, 0x103FCB46):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        def draw(output, active=True):
            draws.clear()
            published.clear()
            cpu.mem_write(0xA18237C6, bytes([output]))
            cpu.mem_write(widget + 0x28, struct.pack("<I", active))
            cpu.reg_write(UC_ARM_REG_SP, stop + 0x2800)
            cpu.reg_write(UC_ARM_REG_R0, widget)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(0x102F1545, stop, count=12000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
            self.assertEqual(published, [int(output == 1)])

        draw(0)
        self.assertEqual(draws[:4], [(0x2ED, (466, 254, 162, 82)),
                                    (0x2D3, (507, 254, 1, 82)),
                                    (0x2D3, (547, 254, 1, 82)),
                                    (0x2D3, (587, 254, 1, 82))])
        self.assertEqual([rect for ink, rect in draws if ink == 1],
                         [(467, 303, 2, 32), (469, 334, 2, 1), (625, 255, 2, 80)])
        self.assertEqual(draws[-4:], [(0x2D3, (466, 254, 162, 1)),
                                     (0x2D3, (466, 335, 162, 1)),
                                     (0x2D3, (466, 255, 1, 80)),
                                     (0x2D3, (627, 255, 1, 80))])
        scale = 0
        draw(0)
        self.assertEqual(len(draws), 8)
        draw(0, active=False)
        self.assertEqual(draws, [(0x2EB, (466, 254, 628, 336))])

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

    def test_photo_disp_selection_survives_lcd_evf_switch(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        stop = 0x20000000
        for address in (stop, 0xA181C000, 0xA1823000, 0xA1829000, loader.STATE & ~4095,
                        0xA18E8000, 0xA201D000, 0xA24E1000, 0xA24F1000, 0xA24F6000,
                        0xA2900000, WORKSPACE & ~4095):
            cpu.mem_map(address, 4096)
        output, mode, movie, page = 0xA18237C6, 0xA18293E4, 0xA24E1E00, 0xA201D65A
        output_mask, shared_setting, old_evf_setting = 0xA181C764, 0xA24F6BCC, 0xA24F6BD0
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
                        0x103EA09E, 0x103681A4, 0x10367C5A):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        def call(entry):
            cpu.reg_write(UC_ARM_REG_SP, stop + 0xFF0)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(entry | 1, stop, count=5000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)

        def select(target):
            cpu.mem_write(output_mask, struct.pack("<I", 1 << target))
            cpu.mem_write(output, bytes([target]))
            cpu.mem_write(mode, bytes([target + 1]))
            call(0x10368F5A)  # Native reload of the current DISP preference.
            return cpu.mem_read(page, 1)[0]

        self.assertEqual(select(2), 0)
        self.assertEqual(cpu.mem_read(shared_setting, 4), struct.pack("<I", 3))
        for index, expected in enumerate((0, 1, 2, 3, 5)):
            self.assertEqual(select(2 if index % 2 else 0), expected)
            call(0x1037061C)  # Native DISP key handler and property write.
        self.assertEqual(select(0), 4)
        self.assertEqual(select(2), 0)  # LCD-only info screen maps to detailed live view.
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
        from z7_extensions.features import iso_double_click_menu_z7 as menu
        from z7_extensions.features import wide_area_af_z7 as wide

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
        cpu.mem_write(MODULE, self.app)
        stop, length, string = 0x20000000, 0x20000004, 0x20000008
        cpu.mem_map(stop, 4096)
        cpu.reg_write(UC_ARM_REG_SP, stop + 0xFF0)
        features = self.report["features"]
        f9 = features["af_on_af_c"]["menu"]
        lookup = int(f9["label_lookup"], 16)
        for resource, expected in ((wide.TITLE, "宽区域AF侦测"), (menu.AF_LABEL, "自定义AF-ON功能"),
                                   (menu.AF_MODE_LABEL, "AF-S切换为AF-C"),
                                   (menu.AF_CENTER_LABEL, "切换为中央单点对焦")):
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
        preference = int(f9["preference"], 16)
        for marker in (0xc76d, 0xc76e, 0):
            cpu.mem_write(preference, struct.pack("<I", marker))
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(int(f9["open"], 16) | 1, stop, count=500)
        self.assertEqual(selected, f9["control_ids"])

        cpu.mem_map(loader.STATE & ~4095, 4096)
        cpu.mem_write(loader.STATE, struct.pack("<I", loader.ACTIVE))
        scatter, ram, _, _ = SCATTER
        callbacks = struct.unpack("<I", cpu.mem_read(scatter + 0xA18367FC - ram + 16, 4))[0]
        render = struct.unpack("<I", cpu.mem_read(callbacks + 16, 4))[0]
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

        for address in (0x104ECF14, 0x10402B96, 0x103FCF5C, 0x103FB344):
            cpu.hook_add(UC_HOOK_CODE, draw, begin=address, end=address)

        def render_row():
            resources.clear()
            cpu.reg_write(UC_ARM_REG_R0, widget)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(render, stop, count=1000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)

        render_row()
        self.assertEqual(resources, [(number, wide.BADGE), (status, 0xD1)])
        self.assertEqual(struct.unpack("<I", cpu.mem_read(number + 0x38, 4))[0], wide.GROUP_STYLE)
        control = menu.AF_CONTROL
        for marker, resource in ((0xc76d, 0xD7), (0xc76e, 0xD7), (0, 0xD1)):
            cpu.mem_write(preference, struct.pack("<I", marker))
            render_row()
            self.assertEqual(resources, [(number, menu.AF_BADGE), (status, resource)])

    def test_f9_center_uses_the_native_point_and_restores_the_previous_area(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R5, UC_ARM_REG_SP,
        )
        from z7_extensions.features import af_on_af_c_z7 as af

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
        cpu.mem_write(MODULE, self.app)
        cpu.mem_map(af.STATE & ~4095, 4096)
        cpu.mem_map(loader.STATE & ~4095, 4096)
        cpu.mem_write(loader.STATE, struct.pack("<I", loader.ACTIVE))
        stop, report = 0x20000000, 0x20000100
        cpu.mem_map(stop, 4096)
        cpu.reg_write(UC_ARM_REG_SP, stop + 0xFF0)
        feature = self.report["features"]["af_on_af_c"]
        cpu.mem_write(int(feature["menu"]["preference"], 16), struct.pack("<I", af.CENTER_MARKER))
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
            cpu.emu_start(int(feature["handler"], 16) | 1, stop, count=500)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)

        def move(command):
            cpu.mem_write(report + 0x38, bytes([command]))
            cpu.reg_write(UC_ARM_REG_R5, report)
            cpu.emu_start(0x101674C9, 0x101674D2, count=100)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x101674D2)
            return cpu.reg_read(UC_ARM_REG_R0)

        for mode, target in ((af.AF_S, af.PINPOINT), (af.AF_C, af.SINGLE_POINT)):
            properties[af.FOCUS_MODE] = mode
            events.clear()
            button(True, True)
            button(True, False)
            self.assertEqual(events, [target, "center"])
            self.assertEqual(properties[af.FOCUS_AREA], target)
            self.assertEqual([move(command) for command in (0, 2, 3, 4)], [0, 4, 4, 4])
            fail_restore = True
            button(False, False)
            self.assertEqual(move(3), 3)
            self.assertEqual(properties[af.FOCUS_AREA], target)
            fail_restore = False
            button(False, False)
            self.assertEqual(properties[af.FOCUS_AREA], 6)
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
        cpu.mem_map(MODULE, (MAX_FILE + 4096) & ~4095)
        cpu.mem_write(MODULE, self.app)
        cpu.mem_map(loader.STATE & ~4095, 4096)
        cpu.mem_map(0x20000000, 4096)
        feature = self.report["features"]["wide_area_af"]
        preference = int(feature["menu"]["preference"], 16)
        decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        for state, toggle, enter_card in ((loader.READY, 1, False),
                                          (loader.ACTIVE, 0, False),
                                          (loader.ACTIVE, 1, True)):
            cpu.mem_write(loader.STATE, struct.pack("<I", state))
            cpu.mem_write(preference, struct.pack("<I", toggle))
            for name, site, _ in wide.SITES:
                with self.subTest(state=state, toggle=toggle, hook=name):
                    entry = int(feature["functions"][name], 16)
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
            (BASE, 0x2000000), (MODULE, 0x10000), (stop, 0x10000),
            (scatter, (length + 4095) & ~4095), (0xA1F96000, 0x5000),
            (0xA2363000, 0x1000), (0xA2367000, 0x5000), (0xA2382000, 0x1000),
            (0xA24F1000, 0x1000), (0xA24F3000, 0x1000),
        ):
            cpu.mem_map(address, size)
        cpu.mem_write(BASE, self.main)
        cpu.mem_write(MODULE, self.app)
        cpu.mem_write(scatter, self.main[source - BASE:source - BASE + length])

        def put(address, fmt, *values):
            cpu.mem_write(address, struct.pack("<" + fmt, *values))

        def read(address, fmt):
            fmt = "<" + fmt
            return struct.unpack(fmt, cpu.mem_read(address, struct.calcsize(fmt)))

        args = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)
        frame, frame_state, callbacks = 0x20001000, 0x20002000, 0x20007000
        af_area, a4_mode, detector = 0xA24F3D60, 0xA24F1784, 0xA236960C
        native_display, visible_overlay = 0xA181B7D8, 0xA1F97604
        pref = int(self.report["features"]["wide_area_af"]["menu"]["preference"], 16)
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
        self.assertEqual(custom, 0x00080038)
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
