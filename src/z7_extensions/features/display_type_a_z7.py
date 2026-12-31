"""Build the Z7 C 3.80 V4 photo-monitor experiment."""

import hashlib
from functools import partial
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from unittest.mock import patch

from ..assembly import assemble, constant, invoke, jump
from ..container import Z7_CONTAINER_SHA256, extract_eg
from ..plan import Plan
from ..platform import z7_380
from . import af_on_af_c_z7, focal_length_menu_z7, focal_length_z7, grid_z7, iso_double_click_z7, liveview_dual
from . import menu_joystick_z7
from .grid_z7 import tail
from .iso_double_click_menu_z7 import install_labels, install_menu
from . import wide_area_af_z7

FOUR_GRID_MAIN_SHA256 = "574932a48ee213989b8ef57e63b38df2d208ab5d7a40624bbc4fde90dda22498"
HORIZON_SITES = (
    (0x104663A2, "2de9f8437e487d4d2030", "horizon_paint"),
    (0x10465C34, "81487cb504780025", "horizon_clear"),
)


RENDER_ENTRIES = {
    "all": ("paint_horizon", "clear_horizon", "paint_battery"),
    "horizon": ("paint_horizon", "clear_horizon"),
    "cached": ("paint_horizon", "clear_horizon", "paint_battery"),
    "battery": ("paint_battery",),
}
FOCAL_MASK_SITE = 0x102F2700
FOCAL_MASK_WINDOW = bytes.fromhex("92f88a21dcb1032c")
PHOTO_DISP_PAGE = 0xA24F6BCC


def _compile_renderer(address, clang, lld, component, cached_state=None):
    symbols = RENDER_ENTRIES[component]
    entries = " ".join(f"LONG({symbol} & ~1);" for symbol in symbols)
    defines = [] if component == "all" else [f"-DZ7_{component.upper()}_ONLY"]
    if component == "horizon":
        from ..card_plan import EVF_HORIZON_HISTORY
        defines.append(f"-DZ7_EVF_HISTORY={EVF_HORIZON_HISTORY:#x}")
    if component == "cached":
        from ..card_relocation import DISPLAY_STATE
        if cached_state:
            defines.append("-DZ7_RELOCATABLE_DISPLAY")
        else:
            defines.append(f"-DZ7_EVF_HISTORY={(address & ~0xffff) + DISPLAY_STATE:#x}")
    with tempfile.TemporaryDirectory(prefix="z7-type-a-") as directory:
        work = Path(directory)
        layout, obj, image = (work / name for name in ("horizon.ld", "horizon.o", "horizon.bin"))
        layout.write_text(f"""ENTRY({symbols[0]})
{f'z7_card_display_state = {(address & ~0xffff) + cached_state:#x};' if cached_state else ''}
SECTIONS {{
 . = {address:#x};
 .entries : {{ {entries} }}
 .text : {{ *(.text.paint) . = ALIGN(4); *(.text.clear) . = ALIGN(4); *(.text.battery) *(.text*) }}
 .rodata : {{ *(.rodata*) }}
 /DISCARD/ : {{ *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.ARM.attributes*) }}
}}
""", encoding="ascii")
        subprocess.run([clang, "--target=arm-none-eabi", "-mcpu=cortex-a15", "-mthumb",
                        "-mfloat-abi=soft", "-Os", "-ffreestanding", "-fno-builtin",
                        "-Wall", "-Wextra", "-Werror", *defines, "-c",
                        Path(__file__).with_suffix(".c"), "-o", obj], check=True)
        subprocess.run([lld, "-T", layout, "--oformat=binary", obj, "-o", image], check=True)
        return image.read_bytes()


def llvm_renderer(llvm_bin=None, *, component="all", cached_state=None):
    """Return a renderer builder that links at the address chosen by the patch plan."""
    clang, lld = (shutil.which(name, path=str(llvm_bin) if llvm_bin is not None else None)
                  for name in ("clang", "ld.lld"))
    if not clang or not lld:
        raise ValueError("Install Clang and LLD, or supply their bin directory")
    return partial(_compile_renderer, clang=clang, lld=lld, component=component, cached_state=cached_state)


def _append_renderer(plan, renderer_for_address, entry_count=3):
    address = plan.address
    binary = renderer_for_address(address)
    header_size = entry_count * 4
    if len(binary) < header_size:
        raise ValueError("Incomplete monitor renderer")
    entries = struct.unpack_from(f"<{entry_count}I", binary)
    if not all(address + header_size <= entry < address + len(binary) and entry % 4 == 0 for entry in entries):
        raise ValueError("Unexpected monitor renderer entry offsets")
    plan.alloc(binary)
    return entries


def _install(plan, address, expected, name, code):
    target = plan.alloc(assemble(code, plan.address, 512))
    plan.edit(address, jump(address, target, len(expected)), name, expected)


def _instructions(plan, address, expected):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

    code = plan.image.read(address, len(expected))
    if code != expected:
        raise ValueError(f"Unexpected source instruction window at {address:#x}")
    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    decoder.detail = True
    instructions = list(decoder.disasm(code, address))
    if sum(insn.size for insn in instructions) != len(expected):
        raise ValueError(f"Incomplete source instruction window at {address:#x}")
    return instructions


def _literal(plan, insn):
    from capstone.arm import ARM_OP_MEM, ARM_REG_PC

    if insn.mnemonic == "ldr" and insn.operands[1].type == ARM_OP_MEM:
        operand = insn.operands[1].mem
        if operand.base == ARM_REG_PC:
            return plan.image.words(((insn.address + 4) & ~3) + operand.disp, 1)[0]
    return None


def _replay(plan, instructions, branch=None):
    """Relocate the checked windows from the user's local image."""
    from capstone import CS_GRP_JUMP

    source = []
    for insn in instructions:
        value = _literal(plan, insn)
        if value is not None:
            source.append(constant(insn.reg_name(insn.operands[0].reg), value))
        elif insn.group(CS_GRP_JUMP):
            if branch is None or insn.operands[-1].imm != branch[0]:
                raise ValueError(f"Unexpected branch at {insn.address:#x}")
            prefix = insn.op_str.rsplit(",", 1)[0] + "," if "," in insn.op_str else ""
            source.append(f"{insn.mnemonic} {prefix}{branch[1]};")
        else:
            source.append(".byte " + ",".join(map(str, insn.bytes)) + ";")
    return " ".join(source)


def _histogram(plan):
    spec = liveview_dual.SPEC
    if plan.image.words(spec["binding"], 1) != (spec["histogram"],):
        raise ValueError("Unexpected native histogram binding")
    gates = (
        (spec["gate"], spec["gate_expected"], 0x103EBB7A, 0x103EBBA0),
        (spec["widget_gate"], spec["widget_expected"], 0x1036D594, 0x1036D59C),
    )
    for index, (address, expected, yes, no) in enumerate(gates):
        code = liveview_dual.gate_code(plan.address, index == 0, yes, no,
                                       spec["snapshot"], spec["ldrb_cmp"])
        target = plan.alloc(code)
        plan.edit(address, jump(address, target, len(expected)), "Histogram DISP 2 and 3 gate", expected)
    masks = spec["masks_expected"]
    plan.edit(spec["histogram"] + 4, struct.pack("<9I", *(mask | mask << 1 for mask in masks)),
              "Histogram visibility on both DISP pages", struct.pack("<9I", *masks))
    rect, baseline = liveview_dual.MONITOR_RECT, 0x102F1670
    bounds = liveview_dual.STOCK_MONITOR_BOUNDS
    if (plan.image.read(rect, 8) != struct.pack("<4h", *bounds)
            or plan.image.read(baseline, 12) != bytes.fromhex("bdf80a00adf806101044401a")):
        raise ValueError("Unexpected native histogram geometry or bar drawing")
    plan.features["histogram"] = dict(display_states=[2, 3], suspend_in_i_menu=True,
                                      lcd_bounds=list(bounds),
                                      rect=hex(rect), baseline_site=hex(baseline))


def _focal_mask():
    # This caller has already saved r4-r8 and lr. Only override the display mask
    # for a focal element owned by the card module's update path.
    return f"""
        cmp r0,#{focal_length_z7.WIDGET_ID}; bne stock_mask;
        {constant('r12', focal_length_z7.STATE)} ldr r12,[r12];
        cmp r12,#0; ble stock_mask;
        movs r0,#0; pop.w {{r4-r8,pc}};
        stock_mask:
    """


def _resident_disp(plan, site, code, stock):
    """Keep pre-activation DISP compatibility only when the loader is enabled."""
    if plan.af_module:
        from .firmware_menu_z7 import MASTER_PREF, MASTER_ON
        code = f"""
            push {{r0,r1}}; {constant('r0', MASTER_PREF)} ldrh r0,[r0];
            movw r1,#{MASTER_ON}; cmp r0,r1; pop {{r0,r1}}; beq enabled;
            {stock}
            enabled: {code}
        """
    resident = plan.resident
    plan.resident_fallbacks[site] = resident.alloc(assemble(code, resident.address, 384))


def _photo_disp(plan, *, card_module=False):
    from ..card_plan import PHOTO_DISP_SELECTED

    # Native display masks are 1 for the monitor, 2 for the external path,
    # and 4 for the viewfinder. Use the monitor's photo property on both.
    selector = f"""
        {invoke(0x103FEF80)} cmp r0,#1; beq common;
        cmp r0,#4; beq common;
        movw r0,#0x2f16; pop {{r4,pc}};
        common: movw r0,#0x2f15; pop {{r4,pc}};
    """
    selector_site = 0x103673CA
    getter_site = 0x101D53AE
    _install(plan, selector_site, bytes.fromhex("97f0d9fd0128f9d042f61674"),
             "Share photo DISP selection between LCD and EVF", selector)
    if plan.image.words(0x114D7B3C, 3) != (7, 4, PHOTO_DISP_PAGE):
        raise ValueError("Unexpected native photo DISP property")
    # The camera already journals the shared photo DISP setting, so return that
    # value on the first live-view entry instead of forcing the detailed page.
    # Page 3 already shows the native standalone horizon without the module.
    # Map the card-only page 5 to it as well.
    clamp_saved_page = "cmp r0,#5; it eq; moveq r0,#3;"
    clamp = ""
    if card_module:
        from ..card_loader import ACTIVE as LOADER_ACTIVE, STATE as LOADER_STATE
        clamp = f"""
        {constant('r3', LOADER_STATE)} ldr r3,[r3]; cmp r3,#{LOADER_ACTIVE}; beq map_output;
        {clamp_saved_page}
        """
    # Retain the established ABI 5 MAIN layout.
    legacy_tail = "" if card_module else "movs r0,#3; b map_output; movs r0,#2; b map_output;"

    def getter(clamp_code):
        return f"""
        movw r1,#0x2f15; cmp r0,r1; bne stock;
        {constant('r1', 0xA24E1E00)} ldr r1,[r1]; cbnz r1,stock;
        {constant('r1', 0xA181C764)} ldr r2,[r1];
        cmp r2,#1; beq photo; cmp r2,#4; bne stock;
        photo: {constant('r1', PHOTO_DISP_PAGE)} ldr r0,[r1];
        {clamp_code}
        map_output: cmp r2,#4; bne done; cmp r0,#4; it eq; moveq r0,#0;
        done: bx lr;
        {legacy_tail}
        stock: {constant('r1', 0x101D5658)} movw r2,#0x1e0; {tail(0x1016FEF2)}
        """

    _install(plan, getter_site, bytes.fromhex("aaa140f2e0129af79dbd"),
             "Restore the previous photo DISP page and map the LCD-only info page", getter(clamp))
    _install(plan, 0x103673DE, bytes.fromhex("10b5354c84f88a01fff7e1ff"),
             "Remember the first photo DISP key selection in this session", f"""
        push {{r4,lr}};
        {constant('r4', 0xA201D4D0)} strb.w r0,[r4,#0x18a];
        {invoke(0x103673AC)} movw r1,#0x2f15; cmp r0,r1; bne write_page;
        {constant('r2', PHOTO_DISP_SELECTED)} movs r1,#1; str r1,[r2];
        write_page: {tail(0x103673EA)}
    """)

    # The selector and getter must agree even when none of the card code is loaded.
    if card_module:
        _resident_disp(plan, selector_site, selector, f"""
            {invoke(0x103FEF80)} cmp r0,#1; beq selected; movw r4,#0x2f16;
            selected: {tail(0x103673C6)}
        """)
        # A previous session can leave the card-only page in the journal.
        # Never pass index 5 to the stock monitor's five-entry DISP table.
        _resident_disp(plan, getter_site, getter(clamp_saved_page), f"""
            movw r1,#0x2f15; cmp r0,r1; bne native;
            {constant('r1', PHOTO_DISP_PAGE)} ldr r1,[r1]; cmp r1,#5; bne native;
            movs r0,#3; bx lr;
            native:
            {constant('r1', 0x101D5658)} movw r2,#0x1e0; {tail(0x1016FEF2)}
        """)


def _horizon_page(plan, focal_length=False, *, defer_focal=False, cached=False):
    focal_fallback = None
    address, expected = 0x1037062A, bytes.fromhex("90f88a01083d2c5c022c")
    ops = _instructions(plan, address, expected)
    prologue = _replay(plan, ops[:2])
    stock_step = _replay(plan, ops[2:3])
    continuation = _replay(plan, ops[3:]) + tail(address + len(expected))
    if cached:
        # The one page with two output representations can be stale until the
        # native GUI reloads on switch. Step from the page that output supports.
        original = prologue + stock_step + continuation
        prologue += f"""
        cmp r0,#4; beq maybe_info; cbnz r0,page_ready;
        maybe_info:
        {constant('r2', 0xA24E1E00)} ldr r2,[r2]; cbnz r2,page_ready;
        {constant('r2', PHOTO_DISP_PAGE)} ldr r2,[r2]; cmp r2,#4; bne page_ready;
        {constant('r2', 0xA181C764)} ldr r2,[r2]; cmp r2,#1; beq just_info;
        cmp r2,#4; it eq; moveq r0,#0; b page_ready;
        just_info: movs r0,#4;
        page_ready:
        """
        _resident_disp(plan, address, prologue + stock_step + continuation, original)
        # Widget registration can still describe the old screen while a DISP key arrives.
        # Use the same physical output that selects the DISP property and skips page 4.
        insert = f"""
        cmp r0,#5; beq info;
        {stock_step} cmp r0,#3; bne next;
        {constant('r3', 0xA24E1E00)} ldr r3,[r3];
        {constant('r2', 0xA181C764)} ldr r2,[r2];
        cmp r2,#1; beq lcd; cmp r2,#4; bne next;
        cbnz r3,next;
        b insert_page;
        lcd:
        cbz r3,insert_page;
        {constant('r2', 0xA18293E4)} ldrb r2,[r2]; cmp r2,#1; bne next;
        insert_page:
        movs r4,#5; b next;
        """
    else:
        insert = f"""
        cmp r0,#5; beq info;
        {stock_step} cmp r0,#3; bne next;
        {constant('r2', 0xA18237C6)} ldrb r2,[r2]; cbz r2,display;
        cmp r2,#2; bne next;
        {constant('r1', 0xA24E1E00)} ldr r1,[r1]; cmp r1,#0; movw r1,#0x138d; bne next;
        display: {constant('r1', 0xA18293E4)} ldrb r1,[r1]; adds r2,#1; cmp r1,r2;
        movw r1,#0x138d; bne next;
        movs r4,#5; b next;
        """
    _install(plan, address, expected, "Insert horizon-only DISP state", f"""
        {prologue}
        {insert}
        info: movs r4,#4;
        next: {continuation}
    """)

    # Page 5 shares the native horizon widgets. Histogram gates see state 5.
    readers = (
        (0x102F289C, "1a4890f88a0140b1", 2, 0x102F28B6),
        (0x102F2994, "e84890f88a0160b1", 2, 0x102F29B6),
        (FOCAL_MASK_SITE, FOCAL_MASK_WINDOW.hex(), 1, 0x102F273E),
        (0x102F28EE, "90f88a01012b0ad0012a", 1, 0x102F290C),
        (0x102F2940, "90f88a0158b10128", 1, 0x102F295E),
        (0x102F5AC8, "90f88a11032973d1", 1, 0x102F5BB8),
        (0x1033778C, "90f88a01032803d1", 1, 0x1033779C),
        (0x1036831C, "96f88a01032808d1", 1, 0x10368336),
        (0x1036DCA8, "95f88a0103285ed1", 1, 0x1036DD6E),
        (0x1036E01C, "95f88a21012a1bd0", 1, 0x1036E05C),
        (0x1036E8B2, "90f88a0148b1012807d0", 1, 0x1036E8CC),
        (0x1036E9E8, "92f88a215ab1012a", 1, 0x1036EA06),
    )
    for address, window, prefix, alternate in readers:
        expected = bytes.fromhex(window)
        ops = _instructions(plan, address, expected)
        load = ops[prefix - 1]
        register = load.reg_name(load.operands[0].reg)
        name = "Use horizon visibility mask on DISP 5" if prefix == 2 else "Reuse native horizon widgets on DISP 5"
        focal_mask = _focal_mask() if address == FOCAL_MASK_SITE and focal_length else ""
        # This reader gates the live-view pose update, which can still run
        # while the i menu has hidden the native horizon widget.
        suspend_update = ""
        if address == 0x1036831C:
            suspend_update = f"""
                {constant('r0', z7_380.SHOOTING_UI_STATE)}
                ldrb r0,[r0]; cmp r0,#{z7_380.I_MENU_STATE}; beq alternate;
            """
        code = f"""
            {focal_mask}
            {suspend_update}
            {_replay(plan, ops[:prefix])} cmp {register},#5; it eq; moveq {register},#3;
            {_replay(plan, ops[prefix:], (alternate, 'alternate'))}
            {tail(address + len(expected))}
            alternate: {tail(alternate)}
        """
        if address == FOCAL_MASK_SITE and defer_focal:
            focal_fallback = plan.alloc(assemble(code, plan.address, 512))
        else:
            _install(plan, address, expected, name, code)

    address, expected = 0x1036913C, bytes.fromhex("032923d110bb0c20")
    ops = _instructions(plan, address, expected)
    skip = 0x10369188
    _install(plan, address, expected, "Invalidate native horizon on DISP 5 entry", f"""
        cmp r1,#5; beq is_horizon; {_replay(plan, ops[:2], (skip, 'skip'))}
        is_horizon: {_replay(plan, ops[2:], (skip, 'skip'))} {tail(address + len(expected))}
        skip: {tail(skip)}
    """)
    return focal_fallback


def _horizon(plan, entries, focal_length=False, *, defer_focal=False, cached=False):
    handoff = ""
    if cached:
        # Let Type A erase a pre-activation frame without re-entering our hook.
        site, window, _ = HORIZON_SITES[1]
        ops = _instructions(plan, site, bytes.fromhex(window))
        native = _replay(plan, ops) + tail(site + len(bytes.fromhex(window)))
        stub = plan.alloc(assemble(native, plan.address, 64))
        handoff = constant("r1", stub | 1)
    for (address, window, name), entry in zip(HORIZON_SITES, entries, strict=True):
        expected = bytes.fromhex(window)
        ops = _instructions(plan, address, expected)
        if name == "horizon_paint":
            if _literal(plan, ops[1]) != _literal(plan, ops[2]):
                raise ValueError("Unexpected native horizon controller references")
            stock = _replay(plan, ops[:2]) + " mov r5,r0; " + _replay(plan, ops[3:])
        else:
            stock = _replay(plan, ops)
        _install(plan, address, expected, name + " Type A LCD", f"""
            push.w {{r0-r5,r12,lr}}; {handoff} {invoke(entry)} cbz r0,original;
            add sp,#4; pop.w {{r1-r5,r12,pc}};
            original: pop.w {{r0-r5,r12,lr}}; {stock}
            {tail(address + len(expected))}
        """)
    focal_fallback = _horizon_page(plan, focal_length, defer_focal=defer_focal, cached=cached)
    plan.features["horizon"] = dict(style="Type A", output="shooting LCD 720x480 and photo EVF 1280x960",
                                    paint=hex(entries[0]), clear=hex(entries[1]), display_states=[3, 5],
                                    roll_degrees=360, cycle=[0, 1, 2, 3, 5, 4], evf_cycle=[0, 1, 2, 3, 5],
                                    reference_rectangles=[[258, 239, 462, 241], [359, 138, 361, 342]],
                                    center_clear_rectangle=[300, 180, 420, 300],
                                    centered_pitch_endpoints=[[-44, -18], [18, 44]],
                                    roll_half_length=4156, stroke_widths=[2, 4],
                                    pitch_max_shift=[30, 58], pitch_visibility_limits=[55, 60])
    return focal_fallback


def _battery(plan, renderer):
    address, expected = 0x10430256, bytes.fromhex("30b5a1b0044600251f95")
    ops = _instructions(plan, address, expected)
    af_gui = getattr(plan, "photo_af_entries", {}).get("z7_custom_wide_gui")
    service_af = f"{invoke(af_gui)} ldm.w sp,{{r0-r3}};" if af_gui else ""
    _install(plan, address, expected, "Replace the native monitor battery icon with its percentage", f"""
        push.w {{r0-r3,r12,lr}}; {service_af} {invoke(renderer)} cbz r0,original;
        pop.w {{r0-r3,r12,pc}};
        original: pop.w {{r0-r3,r12,lr}}; {_replay(plan, ops)}
        {tail(address + len(expected))}
    """)
    plan.features["battery"] = dict(source="native BatteryCheckService",
                                    draw_site=hex(address), bounds=[2, 396, 62, 428],
                                    low_charge_threshold=20,
                                    glyph_size=[11, 19], glyph_coverage_levels=4)


def build(container, llvm_bin=None, *, renderer_for_address=None, iso_double_click=False, af_on_af_c=False,
          focal_length=False, menu_joystick=False, playback_joystick=False, plan_class=Plan,
          resident_horizon=False, cached_horizon=False):
    if hashlib.sha256(container).hexdigest() != Z7_CONTAINER_SHA256:
        raise ValueError("Requires the exact original Nikon Z7 C 3.80 update file")
    if resident_horizon and (plan_class is Plan or renderer_for_address is not None):
        raise ValueError("Resident horizon requires independently linked MAIN and card renderers")
    if renderer_for_address is None:
        renderer_for_address = llvm_renderer(llvm_bin, component="cached" if cached_horizon else
                                             "battery" if resident_horizon else "all")
    stock = extract_eg(container)
    menu_joystick = menu_joystick or playback_joystick
    grid, _ = grid_z7.build(stock, native_choice=True, four_grids=True)
    if hashlib.sha256(grid[:-2]).hexdigest() != FOUR_GRID_MAIN_SHA256:
        raise ValueError("Unexpected four-grid baseline")

    class DisplayPlan(plan_class):
        def finish(self):
            _histogram(self)
            if resident_horizon or cached_horizon:
                self.resident = Plan(stock)
                if cached_horizon:
                    *entries, battery = _append_renderer(self, renderer_for_address)
                    _horizon(self, entries, focal_length=focal_length, cached=True)
                    self.features["horizon"]["storage"] = "Z7APP.BIN in cached heap"
                    display_plan = self
                    fallback = None
                else:
                    renderer = llvm_renderer(llvm_bin, component="horizon")
                    entries = _append_renderer(self.resident, renderer, entry_count=2)
                    fallback = _horizon(self.resident, entries, defer_focal=focal_length)
                    self.resident.features["horizon"]["storage"] = "MAIN"
                    display_plan = self.resident
                _photo_disp(display_plan, card_module=cached_horizon)
                liveview_dual.install_monitor_layout(display_plan, merge_columns=cached_horizon)
                self.features.update(self.resident.features)
                self.features["histogram"].update(
                    lcd_bounds=list(liveview_dual.MONITOR_BOUNDS),
                    lcd_style="Z8-inspired compact luminance",
                    lcd_renderer_site=hex(liveview_dual.ACTIVE_DRAW_SITE),
                    lcd_guide_count=3,
                )
                if cached_horizon:
                    self.features["histogram"].update(
                        lcd_merge_equal_columns=True, lcd_combined_columns=liveview_dual.COMBINED_COLUMNS,
                        lcd_combined_publish="chart range", storage="Z7APP.BIN in cached heap",
                    )
                if fallback is not None:
                    self.resident_fallbacks[FOCAL_MASK_SITE] = fallback
                    code = _focal_mask() + tail(fallback)
                    _install(self, FOCAL_MASK_SITE, FOCAL_MASK_WINDOW, "Card focal length visibility", code)
                if not cached_horizon:
                    battery, = _append_renderer(self, renderer_for_address, entry_count=1)
            else:
                *entries, battery = _append_renderer(self, renderer_for_address)
                _horizon(self, entries, focal_length)
            if getattr(self, "af_module", False):
                from . import photo_subject_af_z7
                lookup = str(llvm_bin) if llvm_bin is not None else None
                toolchain = Path(shutil.which("clang", path=lookup)).parent
                photo_subject_af_z7.prepare(self, toolchain)
            _battery(self, battery)
            state_end = focal_length_menu_z7.PAGE_POINTER + 4 if focal_length else 0
            if focal_length:
                focal_length_z7.install(self)
            if menu_joystick:
                menu_joystick_z7.install(self, playback=playback_joystick)
                state_end = menu_joystick_z7.PAGE_POINTER + 4
            if wide_area_af_z7.PREFERENCE in getattr(self, "card_preferences", {}):
                state_end = wide_area_af_z7.PAGE_POINTER + 4
            if iso_double_click or af_on_af_c:
                iso_double_click_z7.install(self, af_on=af_on_af_c,
                                           additional_labels=grid_z7.GRID_LABELS, state_end=state_end,
                                           focal=focal_length, joystick=menu_joystick)
            elif focal_length or menu_joystick:
                iso_double_click_z7.initialize_state(self, state_end)
                install_menu(self, iso=False, focal=focal_length, joystick=menu_joystick,
                             additional_labels=grid_z7.GRID_LABELS)
            else:
                install_labels(self, grid_z7.GRID_LABELS)
            return super().finish()

    with patch.object(grid_z7, "Plan", DisplayPlan):
        eg, report = grid_z7.build(stock, native_choice=True, four_grids=True, fixed_labels=True)
    if plan_class is not Plan:
        return eg, report
    heap = grid_z7.HEAP_SITE - z7_380.BASE
    if eg[heap:heap + len(grid_z7.HEAP_EXPECTED)] != grid_z7.HEAP_EXPECTED:
        raise ValueError("Native heap initialization changed")
    preset = iso_double_click_z7.PRESET if iso_double_click else "z7-inline-display-v4-emulator-only"
    profile = iso_double_click_z7.PROFILE if iso_double_click else "display-v4"
    if af_on_af_c:
        preset, profile = af_on_af_c_z7.PRESET, af_on_af_c_z7.PROFILE
    report.update(preset=preset, profile=profile,
                  main_payload_sha256=hashlib.sha256(eg[:-2]).hexdigest())
    return eg, report
