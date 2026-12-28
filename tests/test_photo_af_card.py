"""Test a genuine loader activation before exercising the cached AF module."""

import json
import os
from pathlib import Path
import struct
import unittest

from z7_extensions import card_loader as loader
from z7_extensions.card_plan import HEADER, MODULE, TEXT_SETTINGS_TEMPLATE
from z7_extensions.card_relocation import AF_ABI, AF_DISPLAY_STATE, AF_SLOTS
import test_card_load


@unittest.skipUnless(os.environ.get("Z7_CARD_BUILD"), "set Z7_CARD_BUILD to the local photo AF pair")
class PhotoAFCardTests(unittest.TestCase):
    run_load = test_card_load.CardLoadTests.run_load
    activate_cached_image = test_card_load.CardLoadTests.activate_cached_image
    horizon_frames = test_card_load.CardLoadTests.horizon_frames
    test_menu_badges = test_card_load.CardLoadTests.test_firmware_menu_badges_resolve_through_the_native_atlas_reader
    test_resident_notice = test_card_load.CardLoadTests.test_resident_notice_resolves_without_a_card_module
    test_baseline_histogram = test_card_load.CardLoadTests.test_histogram_draws_compact_monitor_and_preserves_other_outputs
    test_baseline_disp = test_card_load.CardLoadTests.test_photo_disp_selection_survives_lcd_evf_switch

    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["Z7_CARD_BUILD"])
        cls.report = json.loads((root / "build.json").read_text())
        if cls.report["abi"] != AF_ABI:
            raise unittest.SkipTest("requires --photo-subject-af")
        cls.app = (root / "Z7APP.BIN").read_bytes()
        cls.main = (root / "loader.main.bin").read_bytes()
        cls.root = root
        cls.feature = cls.report["features"]["photo_subject_af"]
        cls.entries = {name: int(value, 16) for name, value in cls.feature["functions"].items()}

    def test_cacheable_activation_and_stock_fallback(self):
        for app, options in (
            (None, {}), (self.app[:-1], {}), (self.app, {"bad_ram": True}),
            (self.app, {"allocation": 0}), (self.app, {"stage_allocation": 0}),
        ):
            with self.subTest(options=options, length=len(app or b"")):
                state, _, _, calls = self.run_load(app, **options)
                self.assertEqual((state, self.category_count), (loader.READY, 0x80009))
                if "read" in calls:
                    self.assertEqual(calls.count("free_staging"), 1)
        for allocation in (0xA3000120, 0xA44F0120):
            state, _, _, calls = self.run_load(self.app, allocation=allocation)
            self.assertEqual((state, self.category_count), (loader.ACTIVE, 0x80009))
            address, image = self.relocated_image
            self.assertEqual(address & 0xffff, 0)
            self.assertEqual(calls.count("free_staging"), 1)
            self.assertNotIn("free", calls)
            self.assertLess(len(self.app), AF_DISPLAY_STATE)
            self.assertEqual(image[AF_DISPLAY_STATE:AF_DISPLAY_STATE + 0x1000], bytes(0x1000))

    def test_rear_frame_hold(self):
        self.check_frame_hold(0x4000, 1024, 682, False)

    def test_evf_frame_hold(self):
        if not self.report["features"].get("frame_hold", {}).get("evf"):
            self.skipTest("requires --evf-frame-hold")
        for offset in (0, 0x4000):
            for width, height in ((1280, 960), (1024, 682)):
                with self.subTest(offset=offset, width=width):
                    self.check_frame_hold(offset, width, height, True)

    def check_frame_hold(self, offset, width, height, evf):
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2
        feature = self.report["features"].get("frame_hold")
        if not feature:
            self.skipTest("requires --frame-hold")
        size = width * height
        pixels = bytes(range(256)) * (size * 3 // 512)
        expected = bytearray(pixels)
        if feature.get("edge_marks"):
            # Independent pixel bounds, including 2x2 chroma alignment.
            bars = ([(376, 8, 272, 6), (376, 668, 272, 6),
                     (8, 204, 6, 272), (1010, 204, 6, 272)] if width == 1024 else
                    [(464, 10, 352, 8), (464, 942, 352, 8),
                     (10, 304, 8, 352), (1262, 304, 8, 352)])
            for x, y, w, h in bars:
                for row in range(y, y+h):
                    start = row * width + x
                    expected[start:start+w] = bytes([16]) * w
                for row in range(y//2, (y+h)//2):
                    start = size + row * width + x
                    expected[start:start+w] = bytes([128]) * w
        lcd, ctx = 0x20140000 + offset, 0xA1801250 if offset else 0xA1801234
        src, uv = 0xDCAA6800, 0xDCBD3C00
        for app in (None, self.app):
            state = self.run_load(app)[0]
            self.assertEqual(state, loader.ACTIVE if app else loader.READY)
            cpu = self.loader_cpu
            cpu.mem_map(0x20140000, 0x8000)
            cpu.mem_map(0xa201d000, 4096)
            cpu.mem_map(0xa2a04000, 0x4000)
            cpu.mem_map(0xDCA00000, 0x300000)
            cpu.mem_write(src, pixels[:size])
            cpu.mem_write(uv, pixels[size:])

            def put(addr, value):
                cpu.mem_write(addr, struct.pack("<I", value))

            def get(addr):
                return int.from_bytes(cpu.mem_read(addr, 4), "little")

            def display(value, plane=1, entry=0x10241402):
                stack = cpu.reg_read(UC_ARM_REG_SP)
                cpu.reg_write(UC_ARM_REG_R0, ctx)
                cpu.reg_write(UC_ARM_REG_R1, plane)
                cpu.reg_write(UC_ARM_REG_R2, value)
                cpu.reg_write(UC_ARM_REG_LR, 0x20000001)
                cpu.emu_start(entry | 1, 0x20000000, count=6000000)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x20000000)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), stack)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 0)

            self.assertEqual(get(ctx+4), offset)
            put(0xa180a578, ctx)
            put(0xa180a568, int(evf))
            put(0xa181c764, 4 if evf else 1)
            put(0xa181f91c, 0)
            put(0xa1821394, 4 if evf else 1)
            put(0xa18b89e4, 1)
            copy = get(loader.ACTIVE_IMAGE) + feature["frame_offset"]
            for addr in (src, src+size-1, uv, uv+size//2-1, copy, copy+0x100000, copy+feature["frame_bytes"]-1):
                put(0xa2a04000 + (addr >> 20)*4, (addr & 0xfff00000) | 0x14426)
            for off, val in ((0x110, 1), (0x1200, 1), (0x200, 0x300004), (0x204, (height<<16)|width),
                             (0x240, width), (0x250, width), (0x260, 0x100),
                             (0x214, src), (0x224, uv), (0x2110, 1)):
                put(lcd+off, val)
            display(0, 3)
            self.assertEqual(get(lcd+0x2110), 0)
            self.assertEqual(get(lcd+0x110), int(bool(app)))
            if not app:
                self.assertEqual(get(lcd+0x214), src)
                continue
            self.assertEqual((get(lcd+0x214), get(lcd+0x224)), (copy, copy+size))
            if evf:
                # Another controller cannot release a held frame.
                cpu.reg_write(UC_ARM_REG_R0, 0xA1801234 if offset else 0xA1801250)
                cpu.reg_write(UC_ARM_REG_R1, 1)
                cpu.reg_write(UC_ARM_REG_R2, 1)
                cpu.reg_write(UC_ARM_REG_LR, 0x20000001)
                cpu.emu_start(0x10241403, 0x20000000, count=1000)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x20000000)
                self.assertEqual(get(lcd+0x214), copy)
            self.assertEqual(cpu.mem_read(src, size), pixels[:size])
            self.assertEqual(cpu.mem_read(uv, size//2), pixels[size:])
            cpu.mem_write(src, bytes(size))
            cpu.mem_write(uv, bytes(size//2))
            display(0)
            self.assertEqual(cpu.mem_read(copy, len(pixels)), expected)
            put(0xa18b89e4, 0)
            display(1)
            self.assertEqual((get(lcd+0x214), get(lcd+0x224)), (src, uv))
            self.assertEqual(cpu.mem_read(src, size), bytes(size))
            self.assertEqual(cpu.mem_read(uv, size//2), bytes(size//2))
            invalid_inputs = [(0xa18b89e4, 0), (0xa1821394, 2), (0xa201d510, 1),
                              (lcd+0x200, 0x300000), (lcd+0x240, 0), (lcd+0x214, 0)]
            if evf:
                invalid_inputs.extend([(0xa180a568, 0), (0xa181c764, 1), (0xa1821394, 5),
                                       (0xa180a578, 0xA1801234 if offset else 0xA1801250)])
            for addr, invalid in invalid_inputs:
                old = get(addr)
                put(addr, invalid)
                display(0)
                self.assertEqual(get(lcd+0x110), 0)
                display(1)
                put(addr, old)
                put(0xa18b89e4, 1)
            # A new scanout bank while the copy runs makes the snapshot stale.
            from unicorn import UC_HOOK_MEM_WRITE
            hook = cpu.hook_add(UC_HOOK_MEM_WRITE, lambda *_: put(lcd+0x260, 0x200),
                                begin=copy+64, end=copy+67)
            display(0)
            cpu.hook_del(hook)
            self.assertEqual((get(lcd+0x110), get(lcd+0x214), get(lcd+0x224)), (0, src, uv))
            put(lcd+0x260, 0x100)
            display(1)
            display(0)
            self.assertEqual(get(lcd+0x214), copy)
            put(lcd+0x214, src+64)
            display(2, 0, 0x102416CC)
            self.assertEqual((get(lcd+0x214), get(lcd+0x224)), (src+64, uv))
            self.assertEqual(get(lcd+0x260), 0x200)

    def test_burst_interval_activation(self):
        from itertools import product
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
        from z7_extensions.features import burst_z7

        enabled = "burst_interval" in self.report["features"]
        from z7_extensions.platform.z7_380 import BASE, SCATTER
        source, ram, _, _ = SCATTER
        offset = source - BASE + burst_z7.TABLE - ram
        stock = self.main[offset:offset + 168]
        self.assertEqual(struct.unpack_from("<6I", stock, 144), (111, 120, 111, 120, 125, 151))
        for content in (None, self.app[:-1], self.app):
            valid = content is self.app
            self.assertEqual(self.run_load(content)[0], loader.ACTIVE if valid else loader.READY)
            cpu = self.loader_cpu
            expected = stock[:144] + struct.pack("<6I", *([80] * 6)) if enabled and valid else stock
            self.assertEqual(cpu.mem_read(burst_z7.TABLE, 168), expected)
            stack = cpu.reg_read(UC_ARM_REG_SP)
            regs = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
            for a, b, c, d, e in product(range(3), range(6), range(3), range(2), range(2)):
                for reg, arg in zip(regs, (a, b, c, d)):
                    cpu.reg_write(reg, arg)
                cpu.mem_write(stack, struct.pack("<I", e))
                cpu.reg_write(UC_ARM_REG_LR, 0x20000001)
                cpu.emu_start(0x1016B555, 0x20000000, count=40)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x20000000)
                row = b if a == 0 else a + 4
                col = (0 if c == 2 else 2 + d * 2) + e
                value, = struct.unpack_from("<I", expected, 24 * row + 4 * col)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), value)

        if enabled:
            # Simulate a changed final word at startup. Reject before writing any earlier word.
            changed = stock[:-4] + struct.pack("<I", 152)
            self.main = self.main[:offset] + changed + self.main[offset + len(stock):]
            self.assertEqual(self.run_load(self.app)[0], loader.READY)
            self.assertEqual(self.loader_cpu.mem_read(burst_z7.TABLE, 168), changed)

    def test_baseline_horizon_in_cached_image(self):
        self.assertEqual(self.run_load(self.app)[0], loader.ACTIVE)
        for evf in (False, True):
            frames, blank = self.horizon_frames(loader.ACTIVE, evf=evf)
            self.assertEqual(len(set(frames[:3])), 3)
            self.assertEqual(frames[3], blank)

    def test_boot_recovers_late_card_config_and_battery(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

        config = bytearray(b"custom_af_areas=1\ncustom_af_preset=2\ngrid=2\n"
                           b"focal_length=2\nfn2_press=2\nxpan=1\nc2_shape=63\n")
        state, _, _, calls = self.run_load(self.app, auto_times=range(0, 4500, 500),
                                           fail_app_attempts=8, config=config,
                                           config_failures=("open", "read"))
        self.assertEqual((state, calls.count("open"), self.config_opens), (loader.ACTIVE, 9, 1))
        cpu = self.loader_cpu
        delta = self.relocated_image[0] - MODULE
        for address, size in ((0xA24E1000, 0x3000), (0xA2363000, 4096),
                              (0xA201D000, 4096), (0x30000000, 0x160000)):
            cpu.mem_map(address, size)
        area = 0xA24E33F8
        cpu.mem_write(area, struct.pack("<I", 4))
        cpu.mem_write(0xA18237C6, bytes(1))
        cpu.mem_write(0xA1821374, struct.pack("<I", 1))
        image = 0x20002000
        cpu.mem_write(image, struct.pack("<9I", 1, 7, 0, 0, 0, 32 << 16 | 60,
                                         396 << 16 | 2, 428 << 16 | 62, 0x1ff))
        cpu.mem_write(image + 48, struct.pack("<HH", 720, 480))
        published = []

        def native(machine, address, *_):
            if address == 0x10437684:
                machine.mem_write(machine.reg_read(UC_ARM_REG_R0),
                                  struct.pack("<14I", 1, 1, 256, 0, 0, 0, 73, *([0] * 7)))
            if address == 0x103FCB46:
                published.append(machine.reg_read(UC_ARM_REG_R0))
            machine.reg_write(UC_ARM_REG_R0, image + 48 if address == 0x103FA36A else 0x30000000)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        for address in (0x10437684, 0x103FA36A, 0x101E3DDE, 0x1042EB0E, 0x103FCB46, 0x104065B0):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        def call(entry, *args):
            if isinstance(entry, str):
                entry = self.entries[entry] + delta
            for i, value in enumerate(args):
                cpu.reg_write(UC_ARM_REG_R0 + i, value)
            cpu.reg_write(UC_ARM_REG_LR, 0x20000001)
            cpu.emu_start(entry | 1, 0x20000000, count=500000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x20000000)
            return cpu.reg_read(UC_ARM_REG_R0)

        for self.instant, expected in ((4000, 0), (4500, 0), (5000, 2), (6000, 2)):
            call(loader.AUTO_SITE, image)
            self.assertEqual(call("z7_custom_wide_selected"), expected)
        self.assertEqual(published, [0] * 4)
        self.assertTrue(any(cpu.mem_read(0x30000000 + 396 * 720 * 4, 32 * 720 * 4)))
        self.assertEqual(self.config_opens, 3)
        prefs = int(self.report["features"]["card_settings"]["grid"], 16) + delta
        self.assertEqual(struct.unpack("<2I", cpu.mem_read(prefs, 8)), (2, 0xb2))
        self.assertEqual(cpu.mem_read(prefs + 24 * 4, 1), b"\x02")
        cpu.mem_write(area, struct.pack("<I", 6))
        self.assertEqual(call("z7_custom_wide_selected"), 0)
        cpu.mem_write(area, struct.pack("<I", 4))
        call("z7_custom_wide_select_c1")
        self.instant += 1000
        call("z7_custom_wide_gui")
        self.assertIn(b"custom_af_preset=1\n", config)
        self.assertIn(b"xpan=1\n", config)
        self.assertIn(b"c2_shape=63\n", config)
        call("z7_custom_wide_stock_setting", 0x568, 6)
        self.instant += 1000
        call("z7_custom_wide_gui")
        self.assertIn(b"custom_af_preset=0\n", config)

    def test_boot_merges_early_menu_save_and_restores_preset_on_reload(self):
        config = bytearray(b"custom_af_areas=1\ncustom_af_preset=1\nc1_shape=63\ngrid=4\n")
        gui = self.entries["z7_custom_wide_gui"]
        self.run_load(self.app, config=config, config_failures=("open",), changes=(2,),
                      settings_actions=(gui,))
        self.assertIn(b"grid=2\n", config)
        self.assertIn(b"custom_af_preset=1\n", config)
        self.assertIn(b"c1_shape=63\n", config)
        self.run_load(self.app, config=config, changes=(1,))
        self.assertIn(b"custom_af_preset=1\n", config)
        for text in (b"custom_af_areas=1\n", b"custom_af_preset=2\n",
                     b"custom_af_areas=1\ncustom_af_preset=3\n"):
            config = bytearray(text)
            self.run_load(self.app, config=config, changes=(2,))
            self.assertIn(b"custom_af_preset=0\n", config)

    def test_boot_uncertain_config_close_stops_io(self):
        config = bytearray(b"grid=4\n")
        gui = self.entries["z7_custom_wide_gui"]
        self.run_load(self.app, config=config, config_failures=("close",), changes=(2,),
                      settings_actions=(gui,))
        self.assertEqual(self.config_opens, 1)
        self.assertEqual(config, b"grid=4\n")

    def test_boot_missing_card_exhausts_retry_budget(self):
        attempts = self.report["auto_load"]["attempts"]
        state, _, _, calls = self.run_load(None, auto_times=range(0, (attempts + 3) * 500, 500))
        self.assertEqual((state, calls.count("open")), (loader.READY, attempts))

    def test_text_settings_parse_and_survive_reload(self):
        self.assertFalse((self.root / "Z7MENU.DAT").exists())
        self.assertNotIn(b"Z7MENU.DAT", self.app)
        self.assertEqual(self.report["features"]["card_settings"]["file"], "Z7CONFIG.DAT")
        config = bytearray(b"\xef\xbb\xbf# Text\r\n grid = 2 # Compact\r\n"
                           b"grid=3\r\nfocal_length=2\r\niso_double_click=1\r\naf_on=2\r\n"
                           b"wide_area_detection=1\r\nswap_focus=1\r\nfn2_press=2\r\nunknown=1")
        self.assertEqual(self.run_load(self.app, config=config)[0], loader.ACTIVE)
        self.assertEqual(self.restored_preferences[:4], (2, 0xb2, 0xb75a, 0xc76e))
        active, image = self.relocated_image
        control = HEADER + 4 * AF_SLOTS + 20 * 4
        self.assertEqual(struct.unpack_from("<6I", image, control), (0, 0, 1, 0, 2, 0))
        h = self.feature["h_settings"]
        self.assertEqual([entry["position"] for entry in h.values()], [7, 8])
        action = int(h["z7_custom_wide_enabled"]["actions"]["on"], 16)
        self.assertEqual(self.run_load(self.app, config=config,
                                       settings_actions=(action,))[0], loader.ACTIVE)
        self.assertIn(b"grid=2\n", config)
        self.assertIn(b"custom_af_areas=1\n", config)
        self.assertIn(b"fn2_press=2\n", config)
        self.assertEqual(self.run_load(self.app, config=config)[0], loader.ACTIVE)
        _, image = self.relocated_image
        self.assertEqual(struct.unpack_from("<6I", image, control), (0, 0, 1, 0, 2, 0))
        self.assertEqual(self.wide_area_enabled, 1)

    def test_xpan_primary_publisher(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

        menu = self.report["features"]["xpan"]["menu"]
        config = bytearray(b"xpan=2\n")
        self.run_load(self.app, config=config)
        offset = int(menu["preference"], 16) - MODULE
        self.assertEqual(struct.unpack_from("<I", self.relocated_image[1], offset)[0], 0)
        self.run_load(self.app, config=config, settings_actions=(int(menu["actions"]["on"], 16),))
        self.assertIn(b"xpan=1\n", config)
        for module in (None, self.app):
            self.run_load(module, config=config)
            cpu = self.loader_cpu
            frame, size, stop = 0xa5000000, 0x20001000, 0x20000000
            cpu.mem_map(frame, 0x4b0000)
            cpu.mem_map(0xa201d000, 4096)
            cpu.mem_map(0xa24e3000, 4096)
            cpu.mem_map(0xa24e1000, 4096)
            cpu.mem_write(0xa181f91c, struct.pack("<I", 0xa1801000))
            cpu.mem_write(0xa1801008, bytes(4))
            published = []

            def native(machine, pc, length, data):
                if pc == 0x101e9fac:
                    published.append((machine.reg_read(UC_ARM_REG_R0), machine.reg_read(UC_ARM_REG_R1)))
                else:
                    machine.reg_write(UC_ARM_REG_R0, results[pc])
                machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

            results = {0x103fa36a: size, 0x101e3dde: frame, 0x101e3e2a: 1}
            results.update({0x103fa97c: 0, 0x10295822: 37, 0x10413ff4: 0, 0x10414756: 2,
                            0x1042eb0e: 0, 0x10413ffa: 0})
            for pc in (*results, 0x101e9fac):
                cpu.hook_add(UC_HOOK_CODE, native, begin=pc, end=pc)

            def publish(walk=False):
                cpu.reg_write(UC_ARM_REG_R0, 0)
                cpu.reg_write(UC_ARM_REG_LR, stop | 1)
                cpu.emu_start(0x103fcc45 if walk else 0x103fcb47, stop, count=15000000)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
                if walk:
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 37)
                    if not module:
                        self.assertFalse(published)
                        return
                self.assertEqual(published.pop(), (frame, 0x4b0000))

            for output, w, h, edge in ((0, 720, 480, 107), (2, 1280, 960, 243)):
                cpu.mem_write(size, struct.pack("<HH", w, h))
                for addr, value in ((0xa18237c6, output), (0xa18293e4, 3 if output else 0),
                                    (0xa182ed2c, 0), (0xa183de04, 0), (0xa1815cdc, 0)):
                    cpu.mem_write(addr, bytes([value]))
                cpu.mem_write(frame + w * 4 * 90 + 4, b"icon")
                publish(walk=True)
                shade = b"\x01\x01\x01\x81" if module else bytes(4)
                for y in (edge - 1, h - edge):
                    self.assertEqual(cpu.mem_read(frame + w * 4 * y, 4), shade)
                for y in (edge, h - edge - 1):
                    self.assertEqual(cpu.mem_read(frame + w * 4 * y, 4), bytes(4))
                self.assertEqual(cpu.mem_read(frame + w * 4 * 90 + 4, 4), b"icon")
                cpu.mem_write(0xa183de04, b"\x01")
                publish()
                self.assertEqual(cpu.mem_read(frame + w * 4 * (edge-1), 4), bytes(4))
                if module and not output:
                    cpu.mem_write(0xa183de04, bytes(1))
                    cpu.mem_write(0xa24e3044, struct.pack("<I", 4))
                    publish()
                    self.assertEqual(cpu.mem_read(frame + w * 4 * 36, 4), bytes(4))
                    self.assertEqual(cpu.mem_read(frame + w * 4 * 37, 4), shade)
                    cpu.mem_write(0xa24e1e00, struct.pack("<I", 1))
                    publish()
                    self.assertEqual(cpu.mem_read(frame + w * 4 * 37, 4), bytes(4))
                    cpu.mem_write(0xa24e1e00, bytes(4))
                    for area in (2, 8):
                        cpu.mem_write(0xa24e3044, struct.pack("<I", area))
                        publish()
                        self.assertEqual(cpu.mem_read(frame + w * 4 * 90, 4), bytes(4))
                    cpu.mem_write(0xa24e3044, bytes(4))
                    cpu.mem_write(0xa1801008, struct.pack("<I", 1))
                    publish()
                    self.assertEqual(cpu.mem_read(frame + w * 4 * 90, 4), bytes(4))
                    cpu.mem_write(0xa1801008, bytes(4))

    def test_night_settings_reload_and_gamma(self):
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
        from unicorn.arm_const import UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP

        names = ("red_night", "starlight_view")
        menus = [self.report["features"][name]["menu"] for name in names]
        config = bytearray(b"red_night=2\nstarlight_view=99\n")

        def boot(action=None):
            actions = [int(m["actions"][action], 16) for m in menus] if action else ()
            self.assertEqual(self.run_load(self.app, config=config, settings_actions=actions)[0], loader.ACTIVE)
            base, image = self.relocated_image
            return [struct.unpack_from("<I", image, int(m["preference"], 16) - MODULE)[0] for m in menus]

        self.assertEqual(boot(), [0, 0])
        self.assertEqual(boot("on"), [1, 1])
        for name in names:
            self.assertIn(f"{name}=1\n".encode(), config)
        self.assertEqual(boot(), [1, 1])
        cpu = self.loader_cpu
        ctx, stop, stack = 0x20001000, 0x20000000, 0x20010000
        for addr, size in ((0x20140000, 0x10000), (0x24040000, 0x30000), (0xA1D6A000, 4096)):
            cpu.mem_map(addr, size)

        def put(address, *values):
            cpu.mem_write(address, struct.pack(f"<{len(values)}I", *values))

        def run(entry, *args):
            cpu.reg_write(UC_ARM_REG_SP, stack)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            for reg, arg in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
                cpu.reg_write(reg, arg)
            cpu.emu_start(entry | 1, stop, count=100000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), stack)
            return cpu.reg_read(UC_ARM_REG_R0)

        put(0xA180A578, ctx)
        put(ctx, 0, 0x4000, 0x10000)
        put(0x20145200, 3)
        put(0x20145510, 0x202)
        put(0xA1D6AB8C, *([min(i * 8, 255) for i in range(33)] * 6))
        rgb = [ctx + 0x100 * i for i in (1, 2, 3)]
        run(0x1023B232, *rgb)
        put(stack, rgb[2])
        self.assertEqual(run(0x10242F88, ctx, 1, *rgb[:2]), 0)
        red = cpu.mem_read(0x24055200, 68)
        self.assertNotEqual(red, bytes(68))
        for address in (0x24055280, 0x24055300):
            self.assertEqual(cpu.mem_read(address, 68), bytes(68))
        delta = self.relocated_image[0] - MODULE
        # The same register block with a different LUT base must pass all three channels.
        put(ctx + 8, 0)
        put(stack, rgb[2])
        self.assertEqual(run(0x10242F88, ctx, 1, *rgb[:2]), 0)
        self.assertEqual(cpu.mem_read(0x24045280, 68), red)
        put(ctx + 8, 0x10000)
        off, on = (int(menus[0]["actions"][name], 16) + delta for name in ("off", "on"))
        run(off)
        self.assertEqual(cpu.mem_read(0x20145510, 4), struct.pack("<I", 0x206))
        for address in (0x24055280, 0x24055300):
            self.assertEqual(cpu.mem_read(address, 68), red)
        put(0x20145200, 0)
        run(on)
        self.assertEqual(cpu.mem_read(0x24055280, 68), red)
        put(0x20145200, 3)
        put(stack, rgb[2])
        self.assertEqual(run(0x10242F88, ctx, 1, *rgb[:2]), 0)
        self.assertEqual(cpu.mem_read(0x24055280, 68), bytes(68))
        # A: detachment restores the calibrated output even though the stored preference stays on.
        from z7_extensions.features.f2_z7 import UNMOUNT
        volume = ctx + 0x500
        cpu.mem_write(volume + 12, b"A:")
        cpu.mem_write(volume + 0x38, b"\x01")
        cpu.reg_write(UC_ARM_REG_R0, 0)
        cpu.reg_write(UC_ARM_REG_R1, volume)
        cpu.emu_start(UNMOUNT | 1, 0x10254F5E, count=30000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x10254F5E)
        self.assertEqual(cpu.mem_read(0x24055280, 68), red)
        self.assertIn(b"red_night=1\n", config)
        self.assertEqual(boot("off"), [0, 0])
        self.assertEqual(boot(), [0, 0])

    def test_starlight_worker_dispatch(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
        from unicorn.arm_const import UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R5, UC_ARM_REG_SP

        live, capture, root = 0xA2200800, 0xA2200900, 0xA2200000
        matrix, table, nodes = root + 256, root + 512, root + 768
        for app, config in ((None, b""), (self.app, b""), (self.app, b"starlight_view=1\n")):
            self.run_load(app, config=bytearray(config))
            cpu = self.loader_cpu
            cpu.mem_map(root, 4096)
            cpu.mem_map(0xA201D000, 4096)
            cpu.mem_write(0xA180B698, struct.pack("<II", live, capture))
            cpu.mem_write(root + 84, struct.pack("<I", matrix))
            cpu.mem_write(root + 100, struct.pack("<I", table))
            cpu.mem_write(matrix + 0x3A, b"\x01")
            cpu.mem_write(table, struct.pack("<II", 0, nodes) * 3)
            cpu.mem_write(nodes, struct.pack("<66H", *([256] * 65), 0xabcd))
            original = cpu.mem_read(root, 1024)
            cleaned = []

            def flush(machine, pc, size, data):
                cleaned.append((machine.reg_read(UC_ARM_REG_R0), machine.reg_read(UC_ARM_REG_R1)))
                machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

            cpu.hook_add(UC_HOOK_CODE, flush, begin=0x101E9F38, end=0x101E9F38)

            def upload(handle=live, lr=0x100D6187):
                cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
                cpu.reg_write(UC_ARM_REG_LR, lr)
                for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3),
                                      (handle, root, 1, 7)):
                    cpu.reg_write(reg, value)
                cpu.emu_start(0x100D59C7, 0x100D59D2, count=30000)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x100D59D2)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), 0x20010000 - 24)
                self.assertEqual([cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                                           UC_ARM_REG_LR)], [handle, 1, 7, lr])
                return cpu.reg_read(UC_ARM_REG_R5)

            if not config:
                self.assertEqual(upload(), root)
                continue
            self.assertEqual(upload(capture), root)
            self.assertEqual(upload(lr=0x100D620B), root)
            cpu.mem_write(0xA201D510, b"\x01")
            self.assertEqual(upload(), root)
            cpu.mem_write(0xA201D510, b"\0")
            self.assertFalse(cleaned)
            copies = [upload(lr=lr) for lr in (0x100D6187, 0x100D619D, 0x100D61AF, 0x100D61F7, 0x100D6207)]
            self.assertEqual(len(set(copies)), 2)
            self.assertEqual(cleaned, [(addr, 632) for addr in copies])
            for copy in copies:
                pointers, = struct.unpack("<I", cpu.mem_read(copy + 100, 4))
                for slot in (1, 3, 5):
                    curve, = struct.unpack("<I", cpu.mem_read(pointers + 4 * slot, 4))
                    self.assertEqual(struct.unpack("<66H", cpu.mem_read(curve, 132)), (862,) * 65 + (0xabcd,))
            self.assertEqual(cpu.mem_read(root, 1024), original)
            cpu.mem_write(self.relocated_image[0] + HEADER + 4 * (AF_SLOTS + 28), struct.pack("<I", 1))
            self.assertEqual(upload(), root)

    def test_wifi_switch_and_native_country_request(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

        wifi = self.report["features"]["wifi_5ghz"]["menu"]
        self.assertEqual(wifi["row"], 9)
        self.assertIn(b"wifi_5ghz=0\n", TEXT_SETTINGS_TEMPLATE)
        on, off = (int(wifi["actions"][name], 16) for name in ("on", "off"))

        def request(mode, profile, refresh=1):
            cpu = self.loader_cpu
            cpu.mem_write(0xA18804B4, struct.pack("<i", profile))
            calls = []

            def stub(cpu, pc, _size, _data):
                if pc == 0x102DD564:
                    packet = cpu.reg_read(UC_ARM_REG_R0)
                    record_index, = struct.unpack("<I", cpu.mem_read(packet - 4, 4))
                    enabled, country, revision = struct.unpack("<B3xIi", cpu.mem_read(packet + 8, 12))
                    name = bytes(cpu.mem_read(country, 3)) if country else None
                    calls.append((enabled, name, revision, record_index))
                cpu.reg_write(UC_ARM_REG_R0, refresh if pc == 0x101F447A else 1)
                cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

            hooks = [cpu.hook_add(UC_HOOK_CODE, stub, begin=a, end=a)
                     for a in (0x102DD4F2, 0x102DD534, 0x101F447A, 0x102DD564)]
            try:
                cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
                cpu.reg_write(UC_ARM_REG_LR, 0x20000001)
                cpu.reg_write(UC_ARM_REG_R0, mode)
                cpu.emu_start(0x102CE0DB, 0x20000000, count=3000)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x20000000)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), 0x20010000)
            finally:
                for hook in hooks:
                    cpu.hook_del(hook)
            return calls

        stock = [(1, b"AA\0", 7, 7)]
        self.assertEqual(self.run_load(None)[0], loader.READY)
        self.assertEqual(request(0, 7), stock)
        config = bytearray(b"grid=1\nwifi_5ghz=9\n")
        self.assertEqual(self.run_load(self.app, config=config)[0], loader.ACTIVE)
        self.assertEqual(request(0, 7), stock)

        self.assertEqual(self.run_load(self.app, config=config, settings_actions=(on,))[0], loader.ACTIVE)
        self.assertIn(b"wifi_5ghz=1\n", config)
        self.assertEqual(request(0, 7), [(1, b"US\0", -1, 7)])
        self.assertEqual(self.run_load(self.app, config=config)[0], loader.ACTIVE)
        self.assertEqual(request(0, -1), [(1, b"US\0", -1, 7)])
        self.assertEqual(request(0, 25), [(1, b"US\0", -1, 25)])
        self.assertEqual(request(0, 11), [(1, b"\0\0\0", 0, 0)])
        self.assertEqual(request(0, 7, refresh=0), [])
        self.assertEqual(request(1, 7)[0][:3], (0, None, -1))
        self.assertEqual(request(2, 7), [])
        removed = int(wifi["preference"], 16) - MODULE + self.relocated_image[0] - 4
        self.loader_cpu.mem_write(removed, struct.pack("<I", 1))
        self.assertEqual(request(0, 7), stock)

        self.assertEqual(self.run_load(self.app, config=config, settings_actions=(off,))[0], loader.ACTIVE)
        self.assertIn(b"wifi_5ghz=0\n", config)
        self.assertEqual(self.run_load(self.app, config=config)[0], loader.ACTIVE)
        self.assertEqual(request(0, 7), stock)

    def test_custom_area_icons_keep_the_stock_wide_l_pixels(self):
        from io import BytesIO
        from PIL import Image
        from z7_extensions.platform.z7_380 import BASE

        def read_mask(blob, offset, base):
            kind, length, _, _, address = struct.unpack_from("<5I", blob, offset)
            self.assertEqual(kind, 0x100)
            return Image.open(BytesIO(blob[address-base:address-base+length])).convert("L")

        wide = read_mask(self.main, 0x10D0B7C0 - BASE + 20*0x10B7, BASE)
        menu = self.report["features"]["firmware_menu"]
        table = int(menu["bitmap_table"], 16) - MODULE
        suffixes = []
        for resource in self.feature["icons"]:
            icon = read_mask(self.app, table + (resource-menu["bitmap_first"])*20, MODULE)
            self.assertEqual(icon.size, (72, 36))
            self.assertEqual(icon.crop((13, 2, 59, 20)).tobytes(), wide.crop((0, 0, 46, 18)).tobytes())
            self.assertEqual(icon.crop((9, 20, 48, 34)).tobytes(), wide.crop((0, 18, 39, 32)).tobytes())
            suffix = icon.crop((48, 20, 63, 34))
            self.assertTrue(suffix.getbbox())
            suffixes.append(suffix.tobytes())
        self.assertEqual(len(set(suffixes)), 2)
        for index, resource in enumerate(self.feature["live_icons"]):
            icon = read_mask(self.app, table + (resource-menu["bitmap_first"])*20, MODULE)
            original = read_mask(self.main, 0x10D0B7C0 - BASE + 20*(0x10B7 + index % 2), BASE)
            self.assertEqual(icon.size, original.size)
            top = (0, 0, icon.width, 18 + 2*(index % 2))
            self.assertEqual(icon.crop(top).tobytes(), original.crop(top).tobytes())

    def test_i_af_saved_shapes_and_picker_scope(self):
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_SP

        # C1 was saved at 17x7. Cancelling a C2 edit keeps its 5x7 default.
        config = bytearray(b"custom_af_areas=1\nc1_shape=63\nc2_shape=6\nsubject_detection=3\n")
        self.assertEqual(self.run_load(self.app, config=config, a4=2)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        delta = self.relocated_image[0] - MODULE

        def call(name, arg):
            cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
            cpu.reg_write(UC_ARM_REG_LR, 0x20000001)
            cpu.reg_write(UC_ARM_REG_R0, arg)
            cpu.emu_start((self.entries[name] + delta) | 1, 0x20000000, count=5000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x20000000)
            return cpu.reg_read(UC_ARM_REG_R0)

        self.assertEqual(call("z7_custom_wide_dimensions", 1), 0x0711)
        self.assertEqual(call("z7_custom_wide_dimensions", 2), 0x0705)
        cpu.mem_map(0xA2023000, 4096)
        cpu.mem_write(0xA1815CDC, b"\x0d")
        cpu.mem_write(0xA18237C6, bytes(1))
        for layout, tile in ((0x15, 0x21), (0x3e, 0x21), (0x16, 0x22), (0x3f, 0x22)):
            cpu.mem_write(0xA182E00C, bytes([layout]))
            cpu.mem_write(0xA20235A8, bytes([tile]))
            self.assertEqual(call("z7_card_i_af_key", 5), 1)
            self.assertEqual(call("z7_card_i_af_state", 0) & 1, 1)
            self.assertEqual(call("z7_card_i_af_key", 4), 1)
            self.assertEqual(call("z7_card_i_af_state", 0) & 1, 0)

        # Replay native selector initialization for both focus modes in
        # every layout family, stopping at the stock widget constructor.
        family = {0x15: 0x21, 0x16: 0x22, 0x3e: 0x21, 0x3f: 0x22}
        layouts = self.feature["i_menu"]["layouts"]
        self.assertEqual(len(layouts), 8)
        for source, expanded in layouts.items():
            source = int(source)
            expanded += delta
            layout = cpu.mem_read(expanded, 1)[0]
            cpu.mem_write(0xA20235A8, bytes([family[layout]]))
            cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
            cpu.reg_write(UC_ARM_REG_R0, source)
            cpu.reg_write(UC_ARM_REG_R4, 0xA182E00C)
            cpu.emu_start(0x103DBBD1, 0x103DB96E, count=500)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x103DB96E)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), expanded)
            self.assertEqual(bytes(cpu.mem_read(0xA182E074, 4)), struct.pack("<I", expanded))
        for address, other in ((0xA1815CDC, 9), (0xA18237C6, 2), (0xA24E1E00, 1),
                               (0xA182E00C, 0), (0xA20235A8, 0)):
            before = bytes(cpu.mem_read(address, 1))
            cpu.mem_write(address, bytes([other]))
            self.assertEqual(call("z7_card_i_af_key", 5), 0)
            cpu.mem_write(address, before)

    def test_i_af_hint_does_not_stretch_native_ok_ink(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

        self.assertEqual(self.run_load(self.app, config=bytearray(b"custom_af_areas=1\n"),
                                       a4=2)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        cpu.mem_map(0xA2023000, 4096)
        for address, value in ((0xA1815CDC, 13), (0xA18237C6, 0), (0xA182E00C, 0x15),
                               (0xA20235A8, 0x21), (0xA202331C, 5), (0xA1821374, 1)):
            cpu.mem_write(address, struct.pack("<I", value))

        surface, size = 0xA4000000, 0x20002000
        cpu.mem_map(surface, 0x160000)
        cpu.mem_write(size, struct.pack("<HH", 720, 480))
        # The left edge of native OK reaches column 579. A contrasting
        # marker here must stay in the original widget during expansion.
        row = surface + 4 * 720 * (479 - 454)
        marker = struct.pack("<I", 0xfeff00ff)
        cpu.mem_write(row + 579*4, marker)
        results = {0x103FA36A: size, 0x101E3DDE: surface, 0x1042EB0E: 0, 0x103FCB46: 0}

        def native(machine, address, *_):
            machine.reg_write(UC_ARM_REG_R0, results[address])
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        for address in results:
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)
        cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
        cpu.reg_write(UC_ARM_REG_LR, 0x20000001)
        draw = self.entries["z7_card_i_af_draw"] + self.relocated_image[0] - MODULE
        cpu.emu_start(draw | 1, 0x20000000, count=10000000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x20000000)
        self.assertEqual(cpu.mem_read(row + 579*4, 4), marker)
        hint = bytes(cpu.mem_read(row + 430*4, 137*4))
        self.assertNotIn(marker, hint)
        self.assertGreater(len(set(struct.unpack("<137I", hint))), 4)
        # The hold symbol starts at x=434. Its leading gutter must not
        # contain a second vertical stroke inside the native frame.
        for y in range(434, 474):
            line = surface + 4 * 720 * (479 - y)
            self.assertEqual(cpu.mem_read(line + 434*4, 8*4), bytes(8*4), y)

        # The same stock soft keys can arrive in either row order. Their
        # position must anchor both the text and the background rectangles.
        frames = []
        for top_down in (False, True):
            cpu.mem_write(surface, bytes(720*480*4))
            for y in (431, 476):
                line = surface + 4 * 720 * (y if top_down else 479-y)
                cpu.mem_write(line + 475*4, struct.pack("<I", 0xfec4c4c4) * 218)
            cpu.reg_write(UC_ARM_REG_LR, 0x20000001)
            cpu.emu_start(draw | 1, 0x20000000, count=10000000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x20000000)
            pixels = bytes(cpu.mem_read(surface, 720*480*4))
            rows = [pixels[i:i+2880] for i in range(0, len(pixels), 2880)]
            frames.append(rows if top_down else rows[::-1])
        self.assertTrue(frames[0] == frames[1])

    def test_i_af_hooks_replay_stock_without_module(self):
        from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP

        self.assertEqual(self.run_load(None)[0], loader.READY)
        cpu = self.loader_cpu
        for entry, stop, saved, stack in ((0x10386DF0, 0x103F930A, UC_ARM_REG_R5, 16),
                                           (0x10430B0C, 0x10430B14, UC_ARM_REG_R4, 120)):
            cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
            cpu.reg_write(UC_ARM_REG_R0, 5)
            cpu.emu_start(entry | 1, stop, count=200)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
            self.assertEqual(cpu.reg_read(saved), 5)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_SP), 0x20010000 - stack)

    def test_loaded_notice_and_f2_native_menu_rows(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                                       UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R5, UC_ARM_REG_R7,
                                       UC_ARM_REG_R9, UC_ARM_REG_SP)
        from z7_extensions.features import f2_z7, firmware_menu_z7 as menu, wifi_5ghz_z7

        config = bytearray(TEXT_SETTINGS_TEMPLATE)
        self.assertEqual(self.run_load(self.app, config=config)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        stop = 0x20000000
        objects = iter(stop + 0x100 * index for index in (1, 2, *range(4, 13)))
        fence = []

        def put(address, *words):
            cpu.mem_write(address, struct.pack(f"<{len(words)}I", *words))

        def read(address, count=1):
            return struct.unpack(f"<{count}I", cpu.mem_read(address, count * 4))

        def call(entry, *args):
            for reg, arg in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
                cpu.reg_write(reg, arg)
            cpu.reg_write(UC_ARM_REG_SP, stop + 0x10000)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(entry | 1, stop, count=5000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
            return cpu.reg_read(UC_ARM_REG_R0)

        def allocate(machine, _pc, _size, _data):
            self.assertEqual(machine.reg_read(UC_ARM_REG_R0), 44)
            machine.reg_write(UC_ARM_REG_R0, next(objects))
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        def transition(machine, _pc, _size, _data):
            fence.append((machine.reg_read(UC_ARM_REG_R0), machine.reg_read(UC_ARM_REG_R1)))
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        cpu.hook_del(self.loader_native_hooks[loader.ALLOCATE])
        cpu.hook_add(UC_HOOK_CODE, allocate, begin=loader.ALLOCATE, end=loader.ALLOCATE)
        cpu.hook_add(UC_HOOK_CODE, transition, begin=0x10404C42, end=0x10404C42)
        settings = call(0x103FCCC2, 2, menu.PAGE)
        self.assertEqual(read(settings)[0], (menu.PAGE << 16) | 2)
        layout = read(read(settings, 11)[10], 7)
        self.assertEqual(layout[5] & 0xffff, 13)
        self.assertEqual(read(layout[3] + 4 * 28)[0], f2_z7.TITLE)
        self.assertEqual(read(layout[3] + 9 * 28)[0], wifi_5ghz_z7.TITLE)
        def current_page(machine, _pc, _size, _data):
            machine.reg_write(UC_ARM_REG_R0, settings)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, current_page, begin=0x104061EC, end=0x104061EC)
        native_event = read(read(layout[4])[0] + 10 * 16, 4)
        self.assertEqual(native_event[0], 0x25F)
        call(native_event[1])
        self.assertEqual(fence.pop(), (2, menu.NOTICE_PAGE))
        cpu.mem_write(settings + 22, struct.pack("<HH", 0, 4))
        call(native_event[1])
        self.assertEqual(fence.pop(), (2, f2_z7.SWITCH_PAGE))
        cpu.mem_write(settings + 22, struct.pack("<HH", 3, 6))
        call(native_event[1])
        self.assertEqual(fence.pop(), (2, wifi_5ghz_z7.PAGE))
        call(0x104BD4FC, 8, wifi_5ghz_z7.TITLE, stop + 0x300, stop + 0x304)
        ptr, size = read(stop + 0x300, 2)
        self.assertEqual(bytes(cpu.mem_read(ptr, size)).decode("utf-16-le"), "5 GHz Wi-Fi (US)")
        call(0x104BD4FC, 8, menu.NOTICE_APP_VERSION, stop + 0x300, stop + 0x304)
        ptr, size = read(stop + 0x300, 2)
        self.assertEqual(bytes(cpu.mem_read(ptr, size)).decode("utf-16-le"),
                         "Z7APP.BIN版本：" + self.report["release_version"])
        notice = call(0x103FCCC2, 2, menu.NOTICE_PAGE)
        self.assertEqual(read(notice)[0], (menu.NOTICE_PAGE << 16) | 2)

        shown = []
        heading = []

        def draw_bitmap(machine, _pc, _size, _data):
            shown.append((machine.reg_read(UC_ARM_REG_R0), machine.reg_read(UC_ARM_REG_R1)))
            machine.reg_write(UC_ARM_REG_PC, stop)

        def draw_heading(machine, _pc, _size, _data):
            heading.append(machine.reg_read(UC_ARM_REG_R9))
            machine.reg_write(UC_ARM_REG_PC, stop)

        def find_tile_value(machine, _pc, _size, _data):
            self.assertEqual(machine.reg_read(UC_ARM_REG_R0), stop + 0x600)
            self.assertEqual(machine.reg_read(UC_ARM_REG_R2), 0)
            machine.reg_write(UC_ARM_REG_R0, stop + 0x700 + machine.reg_read(UC_ARM_REG_R1) * 4)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        def complete_stock_lookup(machine, _pc, _size, _data):
            machine.reg_write(UC_ARM_REG_PC, stop)

        cpu.hook_add(UC_HOOK_CODE, find_tile_value, begin=0x103FCF5C, end=0x103FCF5C)
        cpu.hook_add(UC_HOOK_CODE, draw_bitmap, begin=0x104F092E, end=0x104F092E)
        cpu.hook_add(UC_HOOK_CODE, draw_heading, begin=0x104F03BE, end=0x104F03BE)
        for resume in (0x104F02F0, 0x104F0804):
            cpu.hook_add(UC_HOOK_CODE, complete_stock_lookup, begin=resume, end=resume)
        prefs = self.relocated_image[0] + HEADER + 4 * AF_SLOTS
        candidate_icon = self.feature["f2"]["4168"]["icons"][1]
        put(prefs + 23 * 4, 1, 2, 1)
        entry, page = stop + 0x400, stop + 0x500
        put(page + 36, stop + 0x600)
        for control, prop, position in ((0x1933, 0x1048, 0), (0x19BC, 0x104C, 1), (0x1949, 0x1054, 4)):
            put(entry, control, 0, 0, prop << 16)
            cpu.reg_write(UC_ARM_REG_R7, entry)
            call(0x104F02E8)
            cpu.reg_write(UC_ARM_REG_R5, position)
            cpu.reg_write(UC_ARM_REG_R9, page)
            call(0x104F07FA, entry)
        self.assertEqual(heading, [f2_z7.OK, f2_z7.CYCLE, f2_z7.OK])
        self.assertEqual(shown, [(stop + 0x700, f2_z7.OK_ICON), (stop + 0x704, candidate_icon),
                                 (stop + 0x710, f2_z7.OK_ICON)])
        put(prefs + 28 * 4, 1)
        call(0x104F02E8)
        call(0x104F07FA, entry)
        self.assertEqual(len(heading), 3)
        self.assertEqual(len(shown), 3)
        put(prefs + 28 * 4, 0)
        put(prefs + 23 * 4, 0, 0, 0)

        assignments = []

        def set_property(machine, _pc, _size, _data):
            assignments.append((machine.reg_read(UC_ARM_REG_R0), machine.reg_read(UC_ARM_REG_R1)))
            machine.reg_write(UC_ARM_REG_R0, 1)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, set_property, begin=0x104065B0, end=0x104065B0)
        buttons = (*f2_z7.BUTTONS, (f2_z7.RECORD_OBJECT, f2_z7.RECORD_PROPERTY, 2))
        for object_address, prop, group, *_ in buttons:
            native = read(read(object_address, 11)[10], 7)
            rows = [read(native[3] + 28 * i, 7) for i in range(native[5] & 0xffff)]
            labels = [row[0] for row in rows]
            if group != 2:
                self.assertLess(labels.index(f2_z7.OK), labels.index(f2_z7.CYCLE))
                navigation = read(0xA182EF1C + group * 4)[0]
                for index in range(len(rows)):
                    self.assertEqual(read(navigation + 20 * index + 16)[0], (7 << 16) | (index // 7))
            else:
                self.assertEqual(len(rows), 25)
                self.assertEqual(labels[9], 0x465)
            if group == 4:
                continue
            for i, (label, assignment) in enumerate(f2_z7.RECORD_DIALS if group == 2 else f2_z7.DIALS):
                index = labels.index(label)
                self.assertTrue(rows[index][4] & 0x40)
                dispatch = read(native[4] + index * 4)[0]
                page_id = f2_z7.DIAL_PAGES[group * 3 + i]
                self.assertEqual(read(dispatch + 5 * 16, 4), (0x239, 0x10404F89, 0, page_id))
                self.assertEqual(read(dispatch + 8 * 16, 4), (0x252, 0x10404F89, 0x10405009, page_id))
                self.assertEqual(read(dispatch + 10 * 16, 4), (0x25F, 0x10404F89, 0, page_id))
                call(0x104025EC, page_id)
                self.assertEqual(fence.pop(), (2, page_id))
                submenu = call(0x103FCCC2, 2, page_id)
                meta = read(read(submenu, 11)[10], 7)
                self.assertEqual(meta[5], 0x20002)
                for choice, saved in ((0, b"1"), (1, b"0")):
                    events = read(meta[4] + choice * 4)[0]
                    call(read(events + 10 * 16, 4)[1])
                    self.assertEqual(assignments.pop(), (prop, assignment))
                    key = (b"swap_quality", b"swap_flash", b"swap_focus")[i]
                    self.assertIn(key + b"=" + saved + b"\n", config)

    def test_f2_switch_and_no_card_fallback(self):
        from z7_extensions.features.f2_z7 import BUTTONS, RECORD_DIALS, RECORD_OBJECT

        def row_counts():
            cpu = self.loader_cpu
            def word(address):
                return struct.unpack("<I", cpu.mem_read(address, 4))[0]
            return tuple(word(word(obj + 40) + 20) & 0xffff for obj, *_ in BUTTONS)

        def record_rows():
            cpu = self.loader_cpu
            metadata, = struct.unpack("<I", cpu.mem_read(RECORD_OBJECT + 40, 4))
            rows, events, counts = struct.unpack("<3I", cpu.mem_read(metadata + 12, 12))
            count = counts & 0xFFFF
            return (tuple(struct.iter_unpack("<7I", cpu.mem_read(rows, 28 * count))),
                    tuple(event for event, in struct.iter_unpack("<I", cpu.mem_read(events, 4 * count))))

        config = bytearray(b"f2_optimization=0\nfn1_press=1\nfn2_press=2\n")
        self.assertEqual(self.run_load(self.app, config=config)[0], loader.ACTIVE)
        self.assertEqual(row_counts(), (42, 42, 23))
        stock_rows, stock_events = record_rows()
        option = self.feature["f2_switch"]["actions"]
        self.assertEqual(self.run_load(self.app, config=config, settings_actions=(int(option["on"], 16),))[0],
                         loader.ACTIVE)
        self.assertEqual(row_counts(), (44, 44, 25))
        self.assertIn(b"f2_optimization=1\n", config)
        rows, events = record_rows()
        record_labels = dict(RECORD_DIALS)
        self.assertEqual(rows, tuple((*row[:4], row[4] | 0x40, *row[5:]) if row[0] in record_labels
                                     else row for row in stock_rows))
        self.assertEqual(tuple(i for i, (old, new) in enumerate(zip(stock_events, events, strict=True))
                               if old != new),
                         tuple(i for i, row in enumerate(stock_rows) if row[0] in record_labels))
        self.assertEqual(self.run_load(self.app, config=config, f2_assignments=(8, 25, 6))[0], loader.ACTIVE)
        body_choices = (0xA24F1898, 0xA24F18A8, 0xA24F18C8)
        fallback = tuple(int.from_bytes(self.loader_cpu.mem_read(addr, 4), "little") for addr in body_choices)
        self.assertEqual(fallback, (0, 0, 6))
        self.assertEqual(self.run_load(None, f2_assignments=fallback)[0], loader.READY)
        self.assertEqual(row_counts(), (42, 42, 23))
        self.assertEqual(tuple(int.from_bytes(self.loader_cpu.mem_read(addr, 4), "little") for addr in body_choices),
                         fallback)
        self.assertEqual(self.run_load(self.app, config=config, settings_actions=(int(option["off"], 16),))[0],
                         loader.ACTIVE)
        self.assertEqual(row_counts(), (42, 42, 23))
        self.assertIn(b"f2_optimization=0\n", config)

    def test_f2_native_unmount_disables_extensions(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                                       UC_ARM_REG_R1, UC_ARM_REG_SP)
        from z7_extensions.features.f2_z7 import UNMOUNT

        self.assertEqual(self.run_load(self.app, config=bytearray(b"fn1_press=1\n"))[0], loader.ACTIVE)
        cpu = self.loader_cpu
        base = self.relocated_image[0]
        prefs = base + HEADER + 4 * AF_SLOTS + 20 * 4
        stop, volume, report = 0x20000000, 0x20002000, 0x20002200

        def call(address, a, b=0):
            for reg, value in ((UC_ARM_REG_R0, a), (UC_ARM_REG_R1, b),
                               (UC_ARM_REG_SP, 0x20010000), (UC_ARM_REG_LR, stop | 1)):
                cpu.reg_write(reg, value)
            cpu.emu_start(address | 1, stop, count=5000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)

        def stock_unmount_io(machine, _pc, _size, _data):
            machine.reg_write(UC_ARM_REG_PC, stop)

        cpu.hook_add(UC_HOOK_CODE, stock_unmount_io, begin=0x10254F5E, end=0x10254F5E)
        for drive, expected in ((b"B:", 0), (b"A:", 1)):
            cpu.mem_write(volume + 12, drive)
            cpu.mem_write(volume + 0x38, b"\x01")
            call(UNMOUNT, 0, volume)
            self.assertEqual(bytes(cpu.mem_read(volume + 0x38, 1)), b"\0")
            self.assertEqual(int.from_bytes(cpu.mem_read(prefs + 8 * 4, 4), "little"), expected)
        entry = self.entries["z7_card_photo_input"] + base - MODULE
        cpu.mem_write(report, struct.pack("<12I", 0x4000, *([0] * 11)))
        call(entry, report)
        self.assertEqual(struct.unpack("<3I", cpu.mem_read(report, 12)), (0x4000, 0, 0))

        # The active child keeps its own row table until a fresh f2 entry.
        def fn1_count():
            return struct.unpack("<H", cpu.mem_read(0xA1871F84, 2))[0]

        self.assertEqual(fn1_count(), 44)
        call(self.entries["z7_card_f2_page_check"] + base - MODULE, 2, 0x161)
        self.assertEqual(fn1_count(), 42)
        self.assertEqual(struct.unpack("<2I", cpu.mem_read(prefs + 6 * 4, 8)), (1, 0))

    def test_native_font_adds_outlines_in_eg(self):
        from z7_extensions.features import native_chinese_z7 as font
        from z7_extensions.platform.z7_380 import BASE

        def word(address):
            return struct.unpack_from("<I", self.main, address - BASE)[0]

        start = word(font.FONT_POINTER) - BASE
        size = word(font.FONT_SIZE)
        original = self.main[font.STOCK_FONT - BASE:font.STOCK_FONT - BASE + font.STOCK_SIZE]
        extended = self.main[start:start + size]
        old_data, = struct.unpack_from("<I", original, 0x30)
        index, data = struct.unpack_from("<II", extended, 0x2c)
        self.assertEqual(extended[data:data + len(original) - old_data], original[old_data:])
        map_start = 0x40 + struct.unpack_from("<I", extended, 0x42)[0]
        count, = struct.unpack_from("<H", extended, map_start)
        end = map_start + 2 + count * 6
        mapping = {first + i: glyph + i for first, glyph, run in
                   struct.iter_unpack("<3H", extended[map_start + 2:end]) for i in range(run)}
        ranges, = struct.unpack_from("<H", extended, index)
        cursor = index + 2
        verified = set()
        for _ in range(ranges):
            first, base, span = struct.unpack_from("<HIH", extended, cursor)
            for char, outline in font.OUTLINES.items():
                identifier = mapping[ord(char)]
                if first <= identifier < first + span:
                    offset, = struct.unpack_from("<H", extended, cursor + 8 + 2 * (identifier - first))
                    record = data + base + offset
                    self.assertGreaterEqual(record, data + len(original) - old_data)
                    self.assertEqual(extended[record:record + len(outline)], outline)
                    verified.add(char)
            cursor += 8 + span * 2
        self.assertEqual(verified, set(font.OUTLINES))

    def test_f2_physical_report_and_candidate_cycle(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP)

        config = bytearray(b"swap_quality=1\nswap_flash=1\nswap_focus=1\nfn2_press=1\nsub_selector_press=2\n")
        self.assertEqual(self.run_load(self.app, config=config)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        delta = self.relocated_image[0] - MODULE
        cpu.mem_map(0xA24E1000, 0x3000)
        cpu.mem_map(0xA24F3000, 0x1000)
        cpu.mem_map(0xA1F90000, 0x1000)
        report, frame, stop = 0x20002000, 0x20002200, 0x20000000

        def call(name, argument):
            cpu.reg_write(UC_ARM_REG_R0, argument)
            cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(self.entries[name] + delta | 1, stop, count=10000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)

        def input_report(*values):
            cpu.mem_write(report, struct.pack("<12I", *values, *([0] * (12 - len(values)))))
            call("z7_card_photo_input", report)
            return struct.unpack("<6I", cpu.mem_read(report, 24))

        cpu.mem_write(0xA1815CDC, b"\x09")
        for assignment in (0x25, 0x20, 0x19, 0x26):
            cpu.mem_write(0xA24F1898, struct.pack("<I", assignment))
            expected = (7, 3) if assignment != 0x26 else (3, 7)
            self.assertEqual(input_report(0x4000, 0, 0, 0, 3, 7)[4:], expected)
            self.assertEqual(input_report(0, 0, 0, 0, 3, 7)[4:], (3, 7))
        prefs = self.relocated_image[0] + HEADER + 4 * AF_SLOTS + 20 * 4
        for index, assignment in enumerate((0x25, 0x19, 0x26)):
            cpu.mem_write(0xA24F18D4, struct.pack("<I", assignment))
            cpu.mem_write(prefs, struct.pack("<3I", *(int(i == index) for i in range(3))))
            self.assertEqual(input_report(0, 0x2000, 0, 0, 3, 7)[4:], (7, 3))
        cpu.mem_write(0xA183DE04, b"\x01")
        self.assertEqual(input_report(0, 0x2000, 0, 0, 3, 7)[4:], (3, 7))
        cpu.mem_write(0xA183DE04, b"\x00")
        cpu.mem_write(prefs + 2 * 4, bytes(4))
        self.assertEqual(input_report(0, 0x2000, 0, 0, 3, 7)[4:], (3, 7))
        self.assertEqual(input_report(0, 0, 0x4000)[:3], (0, 1, 0))
        cpu.mem_write(0xA1F90BF0, bytes(cpu.mem_read(report, 48)))
        call("z7_card_copy_switch_baseline", report)
        self.assertEqual(struct.unpack("<3I", cpu.mem_read(report, 12)), (0, 0, 0x4000))
        self.assertEqual(input_report(0, 0, 0)[:3], (0, 0, 0))

        def timer(machine, _address, _size, _data):
            machine.mem_write(machine.reg_read(UC_ARM_REG_R0), struct.pack("<II", 0, 10))
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, timer, begin=0x101F50B2, end=0x101F50B2)
        for address, value in ((0xA24F3D60, 6), (0xA24F1784, 1), (0xA24E33F4, 1)):
            cpu.mem_write(address, struct.pack("<I", value))
        subjects = struct.pack("<8h", 10, 10, 20, 20, 50, 10, 60, 20)
        cpu.mem_write(frame + 0x21, b"\x01")
        cpu.mem_write(frame + 0x2c, struct.pack("<I", 2))
        cpu.mem_write(frame + 0x38, subjects)
        self.assertEqual(input_report(0, 0, 0x8000)[:3], (0, 0, 0))
        call("z7_cycle_subjects", frame)
        self.assertEqual(bytes(cpu.mem_read(frame + 0x38, 16)), subjects[8:] + subjects[:8])

    def test_h8_restores_enhanced_mode_and_previous_stock_choice(self):
        from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1,
                                       UC_ARM_REG_R2, UC_ARM_REG_SP)

        config = bytearray(TEXT_SETTINGS_TEMPLATE)
        h = self.feature["h_settings"]["z7_card_subject_enabled"]["actions"]
        on, off = (int(h[name], 16) for name in ("on", "off"))
        a4 = self.report["features"]["card_a4"]

        def assert_rows(expected):
            cpu = self.loader_cpu
            scratch = 0x20002000
            cpu.mem_write(scratch, struct.pack("<I", a4["page"]))
            for register, value in ((UC_ARM_REG_R0, scratch), (UC_ARM_REG_R1, 0), (UC_ARM_REG_R2, 0),
                                    (UC_ARM_REG_SP, 0x20010000), (UC_ARM_REG_LR, 0x20000001)):
                cpu.reg_write(register, value)
            cpu.emu_start(0x103FCCCF, 0x20000000, count=5000)
            metadata, = struct.unpack("<I", cpu.mem_read(a4["page"] + 40, 4))
            layout = struct.unpack("<7I", cpu.mem_read(metadata, 28))
            count, = struct.unpack("<I", cpu.mem_read(metadata + 20, 4))
            self.assertEqual(count, expected * 0x10001)
            if expected == 6:
                rows = [struct.unpack("<7I", cpu.mem_read(layout[3] + 28 * i, 28)) for i in range(6)]
                self.assertEqual([row[0] for row in rows], [0x775, 0x4B8, 0x795, 0x7A81, 0x7A82, 0x776])
                self.assertEqual([row[6] for row in rows], [0x1B1D, 0x1989, 0x1B23, 0x7A65, 0x7A68, 0x198A])
                icons = self.feature["subject_icons"]
                self.assertEqual([row[5] for row in rows],
                                 [0x14F1, 0x14F2, 0x14F7, icons["eye_plus"], icons["bird"], 0xD1])

        self.assertEqual(self.run_load(self.app, config=config, a4=3, settings_actions=(on,))[0],
                         loader.ACTIVE)
        self.assertIn(b"subject_detection=3\n", config)
        assert_rows(6)
        self.assertEqual(self.run_load(self.app, config=config, a4=3,
                                       settings_actions=(self.entries["z7_card_select_a4_people"],))[0], loader.ACTIVE)
        gui = self.entries["z7_custom_wide_gui"]
        self.assertEqual(self.run_load(self.app, config=config, a4=2, settings_actions=(gui,))[0],
                         loader.ACTIVE)
        _, image = self.relocated_image
        self.assertEqual(struct.unpack_from("<I", image, self.entries["z7_card_subject_mode"] - MODULE)[0], 1)
        self.assertEqual(self.run_load(self.app, config=config, a4=2,
                                       settings_actions=(gui, off))[0], loader.ACTIVE)
        self.assertEqual(self.loader_cpu.mem_read(0xA24F1784, 4), struct.pack("<I", 3))
        assert_rows(4)

    def test_a4_notes_hook_replays_stock_without_module(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
        from unicorn.arm_const import (UC_ARM_REG_CPSR, UC_ARM_REG_PC, UC_ARM_REG_R4,
                                       UC_ARM_REG_SP)
        from z7_extensions.platform.z7_380 import BASE

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(loader.STATE & ~4095, 4096)
        cpu.mem_write(loader.STATE, struct.pack("<I", loader.READY))
        cpu.mem_map(0x20000000, 4096)
        for control, expected, final in (
            (0x1989, 0x104EE854, 0), (0x198A, 0x104EE850, 1),
            (0x1B1D, 0x104EE854, 0x194), (0x1B23, 0x104EE85A, 0x19A),
            (0x1234, 0x104EE850, 0xFFFFF8AB),
        ):
            with self.subTest(control=hex(control)):
                cpu.reg_write(UC_ARM_REG_SP, 0x20000FF0)
                cpu.reg_write(UC_ARM_REG_R4, control)
                status = cpu.reg_read(UC_ARM_REG_CPSR)
                cpu.reg_write(UC_ARM_REG_CPSR, (status & 0x0FFFFFFF) | 0xA0000000)
                cpu.emu_start(0x104EE838 | 1, expected, count=200)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), expected)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R4), final)

    def test_a4_cursor_notes_hook_replays_stock_without_module(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
        from unicorn.arm_const import (UC_ARM_REG_CPSR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                                       UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4,
                                       UC_ARM_REG_SP)
        from z7_extensions.platform.z7_380 import BASE

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(loader.STATE & ~4095, 4096)
        cpu.mem_write(loader.STATE, struct.pack("<I", loader.READY))
        cpu.mem_map(0x20000000, 4096)
        state = 0x20000100
        cpu.mem_write(state + 0x18, struct.pack("<H", 5))
        cpu.mem_write(state + 0x16, struct.pack("<H", 7))
        cpu.mem_write(state + 0x28, struct.pack("<I", 0x20000200))
        cpu.reg_write(UC_ARM_REG_SP, 0x20000FF0)
        cpu.reg_write(UC_ARM_REG_R4, state)
        status = cpu.reg_read(UC_ARM_REG_CPSR)
        cpu.reg_write(UC_ARM_REG_CPSR, (status & 0x0FFFFFFF) | 0xA0000000)
        cpu.emu_start(0x104F47A8 | 1, 0x104F47B0, count=200)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x104F47B0)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 12)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R1), 7)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R2), 0x20000200)

    def test_a4_parent_value_icon_follows_selected_model(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
        from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                                       UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
                                       UC_ARM_REG_SP)
        from z7_extensions.platform.z7_380 import BASE

        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(BASE, 0x2000000)
        cpu.mem_write(BASE, self.main)
        cpu.mem_map(loader.STATE & ~4095, 4096)
        delta = self.activate_cached_image(cpu, state_mapped=True)
        cpu.mem_map(0x20000000, 0x10000)
        page, stop = 0x20000100, 0x20008000
        cpu.mem_write(page + 0x24, struct.pack("<I", 0x20000200))
        seen = []

        def widget(machine, _pc, _size, _data):
            seen.append(tuple(machine.reg_read(reg) for reg in
                              (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R5)))
            machine.reg_write(UC_ARM_REG_PC, stop)

        cpu.hook_add(UC_HOOK_CODE, widget, begin=0x103FCF5C, end=0x103FCF5C)

        def value_icon(state, enabled, mode):
            cpu.mem_write(loader.STATE, struct.pack("<I", state))
            cpu.mem_write(self.entries["z7_card_subject_enabled"] + delta, struct.pack("<I", enabled))
            cpu.mem_write(self.entries["z7_card_subject_mode"] + delta, struct.pack("<I", mode))
            cpu.reg_write(UC_ARM_REG_SP, 0x20007000)
            cpu.reg_write(UC_ARM_REG_R4, page)
            cpu.reg_write(UC_ARM_REG_R6, 3)
            cpu.reg_write(UC_ARM_REG_R5, 0x14F1)
            cpu.emu_start(0x104ED0B8 | 1, stop, count=500)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)
            return seen[-1]

        icons = self.feature["subject_icons"]
        self.assertEqual(value_icon(loader.READY, 1, 2), (0x20000200, 3, 0, 0x14F1))
        self.assertEqual(value_icon(loader.ACTIVE, 0, 1), (0x20000200, 3, 0, 0x14F1))
        self.assertEqual(value_icon(loader.ACTIVE, 0, 2), (0x20000200, 3, 0, 0x14F1))
        self.assertEqual(value_icon(loader.ACTIVE, 1, 0), (0x20000200, 3, 0, 0x14F1))
        self.assertEqual(value_icon(loader.ACTIVE, 1, 1), (0x20000200, 3, 0, icons["eye_plus"]))
        self.assertEqual(value_icon(loader.ACTIVE, 1, 2), (0x20000200, 3, 0, icons["bird"]))

    def test_editor_subselector_works_with_menu_navigation_off(self):
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_SP
        from z7_extensions.features import menu_joystick_z7 as joy

        self.assertEqual(self.run_load(self.app)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        delta = self.relocated_image[0] - MODULE
        joystick = self.report["features"]["menu_joystick"]
        entry = int(joystick["handler"], 16) + delta
        preference = self.relocated_image[0] + HEADER + 4 * AF_SLOTS + 25 * 4
        self.assertEqual(cpu.mem_read(preference, 2), bytes(2))

        stop, report, stack, pages, root, editor = (0x20000000 + i * 0x100 for i in range(6))

        def put(address, *words):
            cpu.mem_write(address, struct.pack(f"<{len(words)}I", *words))

        put(joy.MENU_STACK, stack)
        put(stack, 8, 2, 2, pages)
        put(pages, root, 0, editor, 0)
        put(root, joy.MENU_ROOT)
        for page, enabled in ((self.feature["size_editor"]["page"], True), (0x85, False)):
            put(editor, (page << 16) | 2)
            for stick in (0x10, 0x20, 0x40, 0x80, joy.JOYSTICK_CENTER):
                with self.subTest(page=hex(page), stick=hex(stick)):
                    put(report, 0, 0, stick)
                    cpu.reg_write(UC_ARM_REG_R0, report)
                    cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
                    cpu.reg_write(UC_ARM_REG_LR, stop | 1)
                    cpu.emu_start(entry | 1, stop, count=512)
                    expected = (stick & 0xf0, int(stick == joy.JOYSTICK_CENTER), 0) if enabled else (0, 0, stick)
                    self.assertEqual(struct.unpack("<3I", cpu.mem_read(report, 12)), expected)

        # The original shutter state is carried across the decoder's next
        # delta. Leaving the editor while held must not create a new press.
        cpu.mem_map(0xA1F90000, 0x1000)
        # The MCU hook only wakes the menu task. This replay owns the page stack.
        cpu.mem_write(0x10406474, bytes.fromhex("00207047"))
        cpu.mem_write(0x104064CC, bytes.fromhex("7047"))
        for page, physical, published in (
            (self.feature["size_editor"]["page"], 0x80000000, 0),
            (0x85, 0xc0000000, 0), (0x85, 0, 0), (0x85, 0x80000000, 0x80000000),
            (self.feature["size_editor"]["page"], 0x00200000, 0),
            (0x85, 0x00200000, 0), (0x85, 0, 0), (0x85, 0x00200000, 0x00200000),
        ):
            put(editor, 2 | page << 16)
            cpu.mem_write(report, struct.pack("<12I", physical, *([0] * 11)))
            for name in ("z7_custom_wide_input", "z7_card_copy_switch_baseline"):
                cpu.reg_write(UC_ARM_REG_R0, report)
                cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
                cpu.reg_write(UC_ARM_REG_LR, stop | 1)
                cpu.emu_start((self.entries[name] + delta) | 1, stop, count=3000)
                expected = published if name == "z7_custom_wide_input" else physical
                self.assertEqual(struct.unpack("<I", cpu.mem_read(report, 4))[0], expected)
                if name == "z7_custom_wide_input":
                    cpu.mem_write(0xA1F90BF0, bytes(cpu.mem_read(report, 48)))

    def test_af_dial_hooks_without_module(self):
        from unicorn.arm_const import (UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                                       UC_ARM_REG_R5, UC_ARM_REG_R9, UC_ARM_REG_SP)

        self.assertEqual(self.run_load(None)[0], loader.READY)
        cpu = self.loader_cpu
        for entry, destination in ((0x1012B20C, 0x1012B210), (0x101D6346, 0x101705B0),
                                   (0x103E26EA, 0x104065B0)):
            with self.subTest(entry=hex(entry)):
                cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
                cpu.reg_write(UC_ARM_REG_R0, 3)
                cpu.reg_write(UC_ARM_REG_R1, 6)
                cpu.reg_write(UC_ARM_REG_R5, 0xA18189E0)
                cpu.reg_write(UC_ARM_REG_R9, 0x568)
                cpu.emu_start(entry | 1, destination, count=200)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), destination)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R1), 6)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0),
                                 {0x1012B20C: 0xA1818A10, 0x101D6346: 3, 0x103E26EA: 0x568}[entry])

    def test_live_preset_survives_stock_echo_and_resizes_on_physical_key_deltas(self):
        from unicorn import UC_HOOK_CODE, UcError
        from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                       UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
                                       UC_ARM_REG_R10, UC_ARM_REG_SP)

        self.assertEqual(self.run_load(self.app)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        base = self.relocated_image[0] - MODULE
        cpu.mem_map(0xA1F90000, 0x1000)
        cpu.mem_map(0xA24E1000, 0x3000)
        cpu.mem_map(0xA24F3000, 0x1000)
        cpu.mem_map(0xA207C000, 0x1000)
        stop, packet, copy = 0x20000000, 0x20002000, 0x20002100
        switch_report, photo_area = 0xA1F90BF0, 0xA24E33F8

        def put(address, *values):
            cpu.mem_write(address, struct.pack(f"<{len(values)}I", *values))

        def call(entry, *args, until=stop):
            if isinstance(entry, str):
                entry = self.entries[entry] + base
            for register, argument in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), args):
                cpu.reg_write(register, argument)
            cpu.reg_write(UC_ARM_REG_SP, 0x20010000)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            try:
                cpu.emu_start(entry | 1, until, count=15000)
            except UcError as error:
                self.fail(f"Input execution stopped at {cpu.reg_read(UC_ARM_REG_PC):#x}: {error}")
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), until)
            return cpu.reg_read(UC_ARM_REG_R0)

        def native(machine, address, *_):
            if address == 0x104065B0:
                self.assertEqual(machine.reg_read(UC_ARM_REG_R0), 0x568)
                put(photo_area, machine.reg_read(UC_ARM_REG_R1))
            result = packet if address == 0x103FF4C4 else 1
            machine.reg_write(UC_ARM_REG_R0, result)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        for address in (0x104065B0, 0x103FF4C4, 0x103FF62E, 0x101B4A84):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        def receive(button_byte, follow_byte=0):
            cpu.mem_write(packet, bytes((button_byte, follow_byte, 0, 0, 0)))
            call(0x102E7F36, 0, 0)
            return struct.unpack("<3I", cpu.mem_read(switch_report, 12))

        cpu.mem_write(0xA1815CDC, b"\x09")
        put(photo_area, 6)
        call("z7_card_enable_wide", 1)
        self.assertEqual(call("z7_custom_wide_select_c1"), 1)
        call(0x101D61EE, 0x568, 4, until=0x101D61F8)  # Native notification for Wide L.
        self.assertEqual(call("z7_custom_wide_selected"), 1)
        for preset in (1, 2, 0):
            if preset:
                call(f"z7_custom_wide_select_c{preset}")
            else:
                call("z7_card_select_stock_wide")
            alt = call(0x102F3294, 4, until=self.entries["z7_card_clear_af_status"] + base)
            normal = cpu.reg_read(UC_ARM_REG_R1)
            self.assertEqual([normal, alt], self.feature["live_icons"][2*preset-2:2*preset]
                             if preset else [0x10B7, 0x10B8])
        # Both native bitmap slots have an independent previously drawn
        # rectangle. Clear the active one on replacement, not on a same-icon redraw.
        status, rows, widget, alternate = (0x20002400 + i * 0x100 for i in range(4))
        put(0x1064D61C, status)
        put(status + 0x2c, rows)
        put(rows, 0x100)
        put(rows + 0x24, alternate)
        put(rows + 0x30, 0x100)
        put(rows + 0x54, widget)
        rect = struct.pack("<4h", 350, 444, 396, 476)
        outlined = struct.pack("<4h", 348, 442, 398, 478)
        put(widget + 4, 4, 0x10B7, 0)
        put(alternate + 4, 4, 0x10B8, 0)
        put(widget + 0x4c, 0x10384969)
        put(alternate + 0x4c, 0x10384969)
        cpu.mem_write(widget + 0x10, rect)
        cpu.mem_write(alternate + 0x10, outlined)
        cpu.mem_write(0x104BCCFA, bytes.fromhex("7047"))
        cpu.mem_write(0x104BCD06, bytes.fromhex("00207047"))
        cpu.mem_write(0x10384968, bytes.fromhex("00207047"))
        cleared = []

        def clear_rectangle(uc, _address, _size, _user):
            cleared.append(bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R0), 8)))
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        clear_hook = cpu.hook_add(UC_HOOK_CODE, clear_rectangle, begin=0x104FFED0, end=0x104FFED0)
        c1, c1_outline = self.feature["live_icons"][:2]
        callback = lambda: struct.unpack("<I", cpu.mem_read(widget + 0x4c, 4))[0]
        call("z7_card_clear_af_status", 0x10B8, 0x10B7, c1)
        self.assertEqual(callback(), 0x10384969)
        call("z7_card_clear_af_status", c1_outline, c1, c1)
        self.assertNotEqual(callback(), 0x10384969)
        call(callback(), widget)
        self.assertEqual(callback(), 0x10384969)
        self.assertEqual(struct.unpack("<I", cpu.mem_read(alternate + 0x4c, 4))[0], 0x10384969)
        self.assertEqual(cleared, [outlined, rect])
        cpu.hook_del(clear_hook)
        call("z7_custom_wide_select_c1")

        self.assertFalse(receive(4)[1] & 0x2000)  # REC alone.
        self.assertEqual(call("z7_custom_wide_dimensions", 1), 0x030d)
        self.assertFalse(receive(4 | 0x40)[0] & 0x80)  # Then physical d-pad right.
        self.assertEqual(call("z7_custom_wide_dimensions", 1), 0x030f)
        receive(4)
        call(0x101B4964, copy)
        self.assertTrue(struct.unpack("<I", cpu.mem_read(copy + 4, 4))[0] & 0x2000)
        put(copy + 8, 0x20)
        call(0x101B493E, copy)  # Sub-selector up arrives as a separate bank.
        self.assertEqual(call("z7_custom_wide_dimensions", 1), 0x050f)
        self.assertEqual(call("z7_custom_wide_dimensions", 2), 0x0705)
        receive(0)
        # Dial assignments must only take priority if a dial actually moved.
        put(0xA24F18D4, 0x26)
        receive(4)
        receive(4 | 0x40)
        self.assertEqual(call("z7_custom_wide_dimensions", 1), 0x0511)
        receive(0)
        put(copy, 0, 0x2000, 0, 0, 1, 0)
        call(0x101B493E, copy)
        self.assertTrue(struct.unpack("<I", cpu.mem_read(switch_report + 4, 4))[0] & 0x2000)
        receive(0)
        call("z7_card_select_stock_wide")  # The explicit stock menu row.
        self.assertEqual(call("z7_custom_wide_selected"), 0)
        self.assertTrue(receive(4)[1] & 0x2000)
        receive(0)
        call("z7_custom_wide_select_c2")
        call(0x101D61EE, 0x568, 6, until=0x101D61F8)  # Different area deselects C2.
        self.assertEqual(call("z7_custom_wide_selected"), 0)

        put(photo_area, 4)
        icons = self.feature["icons"]
        cpu.mem_write(0xA1815CDC, b"\x0d")
        for event, next_stock, preset, icon in (
            (0x41, 6, 1, icons[0]), (0x41, 6, 2, icons[1]),
            (0x40, 3, 1, icons[0]), (0x40, 3, 0, 0x10b7),
        ):
            cpu.reg_write(UC_ARM_REG_R4, event)
            call(0x103E26EA, 0x568, next_stock, until=0x103E26F4)
            self.assertEqual(call("z7_custom_wide_selected"), preset)
            call(0x103DD256, 0xA1843890, 6)
            tile_icons = tuple(struct.unpack("<I", cpu.mem_read(0xA1843898 + i * 20, 4))[0]
                               for i in range(6))
            self.assertEqual(tile_icons, (icon,) * 6 if preset else
                             (0x107a, 0x10b3, 0x10b5, 0x10b9, 0x10b7, 0x10b1))

        # The display owns seven entries. The native property table remains
        # five rows, including the original Wide L icon and title.
        for address in (0x10387F82, 0x10388154):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)
        cpu.mem_write(0xA1815CDC, b"\x0d")
        stock = [0, 1, 3, 4, 6]
        put(0xA182E2FC, len(stock))
        for index, value in enumerate(stock):
            put(0xA182E870 + 8 * index, value, index)
        put(0xA182E074, 0)
        stock_icons = (0x107a, 0x10b3, 0x10b9, 0x10b7, 0x10b1)
        cpu.mem_write(0xA207CAF8, struct.pack("<5H", *stock_icons))
        put(0xA207CB04, 0x6bc, 0x31f, 0x6be, 0x6bf, 0x320)
        ring = [(4, 0), (4, 1), (4, 2), (6, 0), (0, 0), (1, 0), (3, 0)]
        for event, stride in ((0x41, 1), (0x40, -1), (0x42, 1), (0x43, -1)):
            for i in range(len(ring)):
                area, preset = ring[i * stride]
                target, choice = ring[((i + 1) * stride) % len(ring)]
                adjacent = stock[(stock.index(area) + stride) % len(stock)]
                cpu.reg_write(UC_ARM_REG_R4, event)
                cpu.reg_write(UC_ARM_REG_R10, packet)
                put(packet, 5)
                put(0xA182992C, stock.index(area))
                call(0x103E26EA, 0x568, adjacent, until=0x103E2708)
                ordinal = (0, 1, 3, 4, 7, 8, 6).index(6 + choice if choice else target)
                self.assertEqual(bytes(cpu.mem_read(0xA182992C, 4)), struct.pack("<I", ordinal))
                self.assertEqual(bytes(cpu.mem_read(packet, 4)), bytes(4))
                self.assertEqual(struct.unpack("<5H", cpu.mem_read(0xA207CAF8, 10)), stock_icons)
                self.assertEqual(bytes(cpu.mem_read(photo_area, 4)), struct.pack("<I", target))
                self.assertEqual(call("z7_custom_wide_selected"), choice)

        # The Fn engine exposes six rows, even when two are unavailable.
        cpu.mem_write(0xA1815CDC, b"\x09")
        rows = 0xA18189E0
        for i, area in enumerate((0, 1, 2, 3, 4, 6)):
            put(rows + i * 16, area, 0, 0, int(area not in (0, 2)))
        for steps, expected, preset in ((2, 4, 2), (2, 1, 0), (-3, 4, 1), (-8, 3, 0)):
            cpu.reg_write(UC_ARM_REG_R4, packet)
            cpu.reg_write(UC_ARM_REG_R5, rows)
            cpu.reg_write(UC_ARM_REG_R6, steps)
            cpu.reg_write(UC_ARM_REG_R7, 0)
            address = call(0x1012B20C, 1, 5, until=0x1012B210)
            self.assertEqual(address, rows + 16 * expected)
            self.assertEqual(bytes(cpu.mem_read(packet, 4)), struct.pack("<I", expected))
            put(photo_area, expected)
            self.assertEqual(call("z7_custom_wide_selected"), preset)

    def test_late_activation_uses_live_af_geometry_and_filters_subjects(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP,
                                       UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_R5,
                                       UC_ARM_REG_R6, UC_ARM_REG_R8)

        self.assertEqual(self.run_load(self.app)[0], loader.ACTIVE)
        cpu = self.loader_cpu
        delta = self.relocated_image[0] - MODULE
        for base, length in ((0xA24E1000, 0x3000), (0xA24F3000, 0x1000),
                             (0xA2363000, 0x1000), (0xA2367000, 0x5000)):
            cpu.mem_map(base, length)

        def put(address, fmt, *values):
            cpu.mem_write(address, struct.pack("<" + fmt, *values))

        def read(address, fmt):
            return struct.unpack("<" + fmt, cpu.mem_read(address, struct.calcsize("<" + fmt)))

        def native(machine, address, *_):
            if address == 0x104065B0:
                put(0xA24E33F8, "I", 4)
                put(0xA24F3D60, "I", 4)
            machine.reg_write(UC_ARM_REG_R0, 1)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        for address in (0x104065B0, 0x1017095A, 0x1017093E):
            cpu.hook_add(UC_HOOK_CODE, native, begin=address, end=address)

        def call(name, *args):
            sp, stop = 0x2000f000, 0x20000000
            for index, value in enumerate(args):
                cpu.reg_write(UC_ARM_REG_R0 + index, value & 0xffffffff)
            cpu.reg_write(UC_ARM_REG_SP, sp)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            address = self.entries[name] + delta if isinstance(name, str) else name
            cpu.emu_start(address | 1, stop, count=100000)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)

        live, native_bank, row = 0xA2367DDC, 0xA2368604, 36 * 28
        single = (342, 254, 7914, 5250, 292, 324, 16, 16, 260, 292, 29, 17)
        wide = (792, 528, 7466, 4979, 2244, 1503, 16, 16, 738, 491, 7, 7)
        for bank in (live, native_bank):
            put(bank + 9 * 28, "10H2I", *single)
            put(bank + row, "10H2I", *wide)
        put(0xA2363360, "I", 1)
        put(0xA18B619A, "B", 0)
        boxes = (0xA23675DC, 0xA236A270)
        for box in boxes:
            put(box, "4H", 792, 528, 792 + 2244, 528 + 1503)
        put(0xA24F1784, "I", 3)  # Stock animal mode, no supplemental model flags.
        display, viewport, pixels, packet = 0x20008000, 0x20008600, 0x20008620, 0x20008800
        put(display + 4, "B", 4)
        put(viewport, "2H", 1024, 682)

        def draw_size():
            call(0x103653EE, display, viewport, pixels, packet)
            return read(pixels, "2H")

        stock_pixels = draw_size()
        call("z7_card_enable_wide", 1)
        call("z7_custom_wide_select_c1")
        call("z7_custom_wide_update_geometry")
        c1_pixels = draw_size()
        self.assertGreater(c1_pixels[0], stock_pixels[0])
        self.assertLess(c1_pixels[1], stock_pixels[1])
        self.assertEqual(read(live + row + 8, "2H"), (3412, 908))
        for box in boxes:
            left, top, right, bottom = read(box, "4H")
            self.assertEqual((right - left, bottom - top), (3412, 908))
        call("z7_custom_wide_resize", 1, 1)
        call("z7_custom_wide_update_geometry")
        self.assertEqual(read(live + row + 8, "2H"), (3932, 1492))
        resized_pixels = draw_size()
        self.assertGreater(resized_pixels[0], c1_pixels[0])
        self.assertGreater(resized_pixels[1], c1_pixels[1])
        for box in boxes:
            left, top, right, bottom = read(box, "4H")
            self.assertEqual((right - left, bottom - top), (3932, 1492))

        sp, target, result, roi = 0x2000F000, 0x20002000, 0x20004000, 0x20006000
        put(roi, "4h", 10, 20, 100, 90)
        put(sp + 0x30, "I", roi)
        put(result + 0x20, "2B", 0, 2)
        put(result + 0x2c, "I", 1)
        put(result + 0x34, "2H", 640, 480)
        for box, expected in (((30, 40, 60, 80), 1), ((110, 40, 150, 80), 0)):
            put(result + 0x38, "4h", *box)
            put(target + 0x28c, "I", 17)
            for register, value in ((UC_ARM_REG_SP, sp), (UC_ARM_REG_R4, target),
                                    (UC_ARM_REG_R5, 0), (UC_ARM_REG_R6, result), (UC_ARM_REG_R8, 0)):
                cpu.reg_write(register, value)
            cpu.emu_start(0x10169E57, 0x1016A088, count=6500)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x1016A088)
            self.assertEqual(read(target + 0x28c, "I"), (expected,))
        call("z7_custom_wide_select_c2")
        call("z7_custom_wide_update_geometry")
        c2_pixels = draw_size()
        self.assertLess(c2_pixels[0], stock_pixels[0])
        self.assertGreater(c2_pixels[1], stock_pixels[1])
        call("z7_custom_wide_resize", -1, -1)
        call("z7_custom_wide_update_geometry")
        resized_c2 = draw_size()
        self.assertLess(resized_c2[0], c2_pixels[0])
        self.assertLess(resized_c2[1], c2_pixels[1])
        call("z7_card_enable_wide", 0)
        call("z7_custom_wide_update_geometry")
        self.assertEqual(read(live + row, "10H2I"), wide)
        self.assertEqual(draw_size(), stock_pixels)
