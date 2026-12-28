"""Exercise the freestanding Z7 pixel-shift code without firmware or a camera."""
from pathlib import Path
import importlib.util
import shutil
import subprocess
import tempfile
import unittest


class PixelShiftTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "requires host C compiler")
    def test_capture_calibration_and_reconstruction(self):
        tests = Path(__file__).resolve().parent
        source = tests.parent / "src" / "z7_extensions"
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / "pixel_shift"
            subprocess.run([
                "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                "-I", source, source / "pixel_shift.c", tests / "pixel_shift_host.c",
                "-lm", "-o", exe,
            ], check=True)
            subprocess.run([exe], check=True, cwd=directory)

    @unittest.skipUnless(shutil.which("clang") and shutil.which("ld.lld"), "requires clang and LLD")
    @unittest.skipUnless(importlib.util.find_spec("unicorn"), "requires unicorn")
    def test_thumb_plan(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
        from unicorn.arm_const import (
            UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_PC,
        )
        import struct

        source = Path(__file__).resolve().parents[1] / "src" / "z7_extensions"
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "core.bin"
            script = Path(directory) / "layout.ld"
            script.write_text(
                "SECTIONS { .text 0x10000 : { *(.text.ps_plan) *(.text*) *(.rodata*) }"
                " /DISCARD/ : { *(.ARM.exidx*) } }"
                ' ASSERT(ps_plan == 0x10001, "unexpected Thumb entry")'
            )
            subprocess.run([
                "clang", "--target=arm-none-eabi", "-mcpu=cortex-a9", "-mthumb",
                "-mfloat-abi=soft", "-Os", "-ffreestanding", "-nostdlib", "-fuse-ld=lld",
                "-ffunction-sections", "-Wall", "-Wextra", "-Werror",
                "-Wl,--oformat=binary", "-T", script,
                "-Wl,-e,ps_plan", source / "pixel_shift.c", "-o", binary,
            ], check=True)
            code = binary.read_bytes()
        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(0x10000, 0x40000)
        cpu.mem_write(0x10000, code)
        cpu.reg_write(UC_ARM_REG_R0, 0x40000)
        cpu.reg_write(UC_ARM_REG_R1, 32)
        cpu.reg_write(UC_ARM_REG_SP, 0x4fff0)
        cpu.reg_write(UC_ARM_REG_LR, 0x48001)
        cpu.emu_start(0x10001, 0x48000, count=10000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x48000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 1)
        plan = cpu.mem_read(0x40000, 260)
        self.assertEqual(struct.unpack_from("<I", plan)[0], 32)
        self.assertEqual(struct.unpack_from("<ii", plan, 4+10*8), (30, 27))
        self.assertEqual(plan[4:132], plan[132:])
