"""Link feature code into card RAM and inventory its loader hooks."""

from dataclasses import dataclass
import hashlib
import struct
import subprocess
import tempfile
from pathlib import Path
import zlib

from capstone import Cs, CS_ARCH_ARM, CS_GRP_JUMP, CS_MODE_THUMB
from capstone.arm import ARM_OP_MEM, ARM_REG_PC, ARM_INS_BL, ARM_INS_BLX, ARM_INS_LDR

from .assembly import assemble, constant, invoke
from .features import af_on_af_c_z7, focal_length_menu_z7, grid_native_z7, iso_double_click_z7, liveview_dual, menu_joystick_z7
from .features import wide_area_af_z7
from .features import wifi_5ghz_z7
from .features.grid_z7 import tail
from .plan import Plan

MODULE = 0xA9700000
HEADER = 64
SLOTS = 64
CODE_OFFSET = HEADER + 4 * SLOTS
ABI = 5
DIGEST_SIZE = 32
CONTRACT_MAGIC = b"WLZ7"
SETTINGS_NAME = "Z7MENU.DAT"
TEXT_SETTINGS_NAME = "Z7CONFIG.DAT"
TEXT_SETTINGS_TEMPLATE = b"""# WonderLantern Z7 configuration. See docs/Z7CONFIG.md.
grid=1
focal_length=0
iso_double_click=0
af_on=0
wide_area_detection=0
custom_af_areas=0
custom_af_preset=0
c1_shape=13
c2_shape=6
subject_detection=0
stock_subject_mode=0
swap_quality=0
swap_flash=0
swap_focus=0
fn1_press=0
fn2_press=0
sub_selector_press=0
f2_optimization=1
wifi_5ghz=0
red_night=0
starlight_view=0
"""
SETTINGS_MAGIC = 0x3143375A
MAX_FILE = HEADER + 32768 + DIGEST_SIZE
WORKSPACE = (MODULE + MAX_FILE + 64) & ~63
PHOTO_DISP_SELECTED = WORKSPACE + 8
EVF_HORIZON_HISTORY = WORKSPACE + 16
RESIDENT_MENU_OFFSET, RESIDENT_NOTICE_OFFSET = 48, 52


@dataclass(frozen=True)
class Hook:
    site: int
    stock: bytes
    target: int
    pointer: bool = False
    enabled_by: int = 0
    fallback: int = 0


def relocate(image, site, data, *, literals=None, instructions=None):
    """Replay a checked stock window without changing flags or scratch registers."""
    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    decoder.detail = True
    ops = list(decoder.disasm(data, site))
    if sum(op.size for op in ops) != len(data):
        raise ValueError(f"Incomplete Thumb window at {site:#x}")
    literals = literals or {}
    instructions = instructions or {}
    labels = {op.address: f"insn_{op.address:x}" for op in ops}
    resume = site + len(data)
    body, veneers = [], []
    for op in ops:
        address = op.address
        body.append(labels[address] + ":")
        if address in instructions:
            body.append(instructions[address])
        elif (op.id == ARM_INS_LDR and op.operands[1].type == ARM_OP_MEM
              and op.operands[1].mem.base == ARM_REG_PC):
            location = ((address + 4) & ~3) + op.operands[1].mem.disp
            value = literals[location] if location in literals else image.words(location, 1)[0]
            body.append(constant(op.reg_name(op.operands[0].reg), value))
        elif op.id in (ARM_INS_BL, ARM_INS_BLX):
            target = op.operands[0].imm
            label = f"call_{address:x}"
            body.extend((f"bl {label};", constant("lr", (address + op.size) | 1)))
            veneers.append(f"{label}: .balign 4; ldr.w pc,[pc,#0]; "
                           f".word {target | (op.id == ARM_INS_BL)};")
        elif op.group(CS_GRP_JUMP):
            if not (op.mnemonic.startswith("b") or op.mnemonic in ("cbz", "cbnz")):
                raise ValueError(f"Unsupported branch at {address:#x}")
            target = op.operands[-1].imm
            label = labels.get(target, f"exit_{address:x}")
            prefix = op.op_str.rsplit(",", 1)[0] + "," if "," in op.op_str else ""
            body.append(f"{op.mnemonic} {prefix}{label};")
            if target not in labels:
                veneers.append(f"{label}: {tail(target)}")
        else:
            if any(reg == ARM_REG_PC for reg in op.regs_access()[0]):
                raise ValueError(f"Unhandled PC-relative instruction at {address:#x}")
            body.append(".byte " + ",".join(map(str, op.bytes)) + ";")
    return " ".join([*body, tail(resume), *veneers])


def default_settings_file():
    slot = struct.pack("<3I", SETTINGS_MAGIC, 1, 255)
    return slot + struct.pack("<I", zlib.crc32(slot)) + bytes(16)


def compile_settings(plan, clang, lld):
    """Link the card's native file calls and keep their entry addresses in its own payload."""
    from .card_loader import FULL_PRESS, RELEASE_REQUESTS
    start = plan.address
    entries = getattr(plan, "photo_af_entries", None)
    symbols = (f"af_pack = {entries['z7_card_pack_preferences'] | 1:#x}; "
               f"af_restore = {entries['z7_card_restore_preferences'] | 1:#x}; "
               f"config_buffer = {plan.config_buffer:#x};" if entries else "")
    linked = {**getattr(plan, "crop_entries", {}), **getattr(plan, "xpan_entries", {}), **getattr(plan, "hpp_entries", {}), **getattr(plan, "night_entries", {}),
              **getattr(plan, "hold_entries", {}), **getattr(plan, "og_entries", {})}
    if entries:
        linked["config_retry"] = plan.config_retry
    hold_flags = []
    if hasattr(plan, "hold_state"):
        from .card_loader import ACTIVE_IMAGE
        hold_flags = [f"-DZ7_HOLD_STATE={plan.hold_state:#x}", f"-DZ7_ACTIVE_IMAGE={ACTIVE_IMAGE:#x}",
                      f"-DZ7_FRAME_OFFSET={plan.features['frame_hold']['frame_offset']}", f"-DZ7_FRAME_BYTES={plan.hold_bytes}",
                      f"-DZ7_HOLD_EVF={int(plan.hold_evf)}"]
    if hasattr(plan, "xpan_area"):
        from .card_loader import ACTIVE_IMAGE
        from .card_relocation import AF_STATE_BYTES
        hold_flags = [f"-DZ7_ACTIVE_IMAGE={ACTIVE_IMAGE:#x}",
                      f"-DZ7_FRAME_OFFSET={plan.af_display_state + AF_STATE_BYTES}"]
    extra = " ".join(f"LONG({name} & ~1);" for name in linked)
    with tempfile.TemporaryDirectory(prefix="z7-config-") as temp:
        work = Path(temp)
        obj = work / "settings.o"
        image = work / "settings.bin"
        layout = work / "settings.ld"
        layout.write_text(f"""ENTRY(config_load)
{symbols}
SECTIONS {{
 . = {start:#x};
 .entries : {{ LONG(config_load & ~1); LONG(config_save & ~1); {extra} }}
 .text : {{ *(.text.config_load) *(.text.config_save) *(.text*) }}
 .rodata : {{ *(.rodata*) }}
 /DISCARD/ : {{ *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.ARM.attributes*) }}
}}
""", encoding="ascii")
        subprocess.run([clang, "--target=arm-none-eabi", "-mcpu=cortex-a15", "-mthumb",
                        "-mfloat-abi=soft", "-Oz" if hold_flags else "-Os", "-ffreestanding", "-fno-builtin",
                        "-Wall", "-Wextra", "-Werror", f"-DZ7_SETTINGS={plan.module_base + HEADER + 4 * plan.slots:#x}",
                        *(["-DZ7_FIRMWARE_MENU"] if getattr(plan, "firmware_menu", False) else []),
                        *(["-DZ7_CARD_AF_SETTINGS",
                           f"-DZ7_FULL_PRESS={FULL_PRESS:#x}",
                           f"-DZ7_RELEASE_REQUESTS={RELEASE_REQUESTS:#x}",
                           f"-DZ7_WIFI_5GHZ_SLOT={wifi_5ghz_z7.SETTINGS_SLOT}",
                           f"-DZ7_NIGHT_RAM={plan.night_ram:#x}",
                           f"-DZ7_GAMMA_ORIGINAL={plan.gamma_original:#x}"] if entries else []),
                        *([f"-DZ7_OG_SHADOW={plan.og_shadow:#x}"] if hasattr(plan, "og_shadow") else []),
                        *([f"-DZ7_HPP={plan.hpp_state:#x}", f"-DHPP_ICON={plan.hpp_icon}"]
                          if hasattr(plan, "hpp_state") else []),
                        *([f"-DZ7_XPAN_AREA={plan.xpan_area:#x}", f"-DZ7_AREA_META={plan.area_meta:#x}"] if hasattr(plan, "xpan_area") else []),
                        *(["-DZ7_XPAN_OBSERVE"] if getattr(plan, "xpan_observe", False) else []),
                        *hold_flags, "-c", Path(__file__).with_name("card_settings.c"),
                        "-o", obj], check=True)
        subprocess.run([lld, "-T", layout, "--oformat=binary", obj, "-o", image], check=True)
        blob = image.read_bytes()
    load, save = struct.unpack_from("<II", blob)
    plan.alloc(blob)
    for index, stub in enumerate(linked.values(), 2):
        entry, = struct.unpack_from("<I", blob, index * 4)
        plan.put(stub, assemble(tail(entry), stub, 8))
    plan.put(plan.card_save, assemble(tail(save), plan.card_save, 8))
    return load


class CardPlan(Plan):
    def __init__(self, source, platform, *, module_base=MODULE, slots=SLOTS, af_module=False):
        super().__init__(source, platform)
        self.module_base = module_base
        self.slots = slots
        self.af_module = af_module
        settings = self.alloc(bytes((wifi_5ghz_z7.SETTINGS_SLOT + 6 if af_module else 10) * 4))
        native = (grid_native_z7.RAW, focal_length_menu_z7.PREFERENCE, iso_double_click_z7.PREFERENCE,
                  af_on_af_c_z7.PREFERENCE, menu_joystick_z7.PREFERENCE)
        self.card_preferences = {address: settings + index * 4 for index, address in enumerate(native)}
        self.card_preferences[wide_area_af_z7.PREFERENCE] = settings + 9 * 4
        self.f2_options = settings + 20 * 4
        self.card_save = self.alloc(bytes(8))
        if af_module:
            self.config_retry = self.alloc(bytes(8))
            self.wifi_5ghz = settings + 4 * wifi_5ghz_z7.SETTINGS_SLOT
            self.f2_layout_apply = self.alloc(bytes(8))
        self.resident_fallbacks = {}

    @property
    def address(self):
        return self.module_base + HEADER + 4 * self.slots + len(self.tail)

    def put(self, address, data):
        offset = address - self.module_base - HEADER - 4 * self.slots
        if offset < 0 or offset + len(data) > len(self.tail):
            raise ValueError("Card write outside owned code/data")
        self.tail[offset:offset + len(data)] = data

    def finish(self):
        return self, self.features


# Read-only group metadata is selected through guarded stock readers.
# The other reference to the second table finds the first representative of an
# existing category. Appending entries cannot change that representative.
GROUP_LITERALS = (0x104ECB0C, 0x104F7954)
GROUP_COUNTS = (0x104EC8C4, 0x104F7578, 0x104F7614)
GROUP_READERS = ((0x104EC8BE, 12), (0x104EC8CE, 10), (0x104F7554, 42), (0x104F75F0, 42))
CALLBACKS = (0x1064C744, 0x1066CB1C, 0x1066CEB8)
RAM_EDITS = (0xA1827408, 0xA1836FB4, 0xA18719F4)
ZERO_FILL_LENGTH = 0x100340B8


def layout(plan, extra_hooks=()):
    stock = plan.image
    scatter, runtime, length, _ = plan.platform.SCATTER
    hooks, ram, group = list(extra_hooks), {}, {}
    ram_edits = RAM_EDITS
    callbacks = CALLBACKS
    if plan.features.get("histogram", {}).get("storage") == "Z7APP.BIN in cached heap":
        ram_edits += (liveview_dual.MONITOR_RECT,)
    expected_group_edits = GROUP_LITERALS + GROUP_COUNTS
    if getattr(plan, "firmware_menu", False):
        ram_edits = tuple(address for address in ram_edits if address not in (0xA1836FB4, 0xA18719F4))
        expected_group_edits = ()
    if plan.af_module:
        ram_edits += tuple(plan.f2_ram_edits)
        if hasattr(plan, "xpan_area"):
            ram_edits += (0xA1833E34,)
        callbacks += (0x1066BF90,)
    state_size = None
    for edit in plan.edits:
        site = edit.offset + plan.platform.BASE
        before, after = edit.expected, edit.replacement
        if site in GROUP_LITERALS + GROUP_COUNTS:
            group[site] = int.from_bytes(after, "little")
        elif site == ZERO_FILL_LENGTH:
            state_size = int.from_bytes(after, "little") - int.from_bytes(before, "little")
        elif scatter <= site < scatter + length and runtime + site - scatter in ram_edits:
            ram[runtime + site - scatter] = (before, after)
        elif site in callbacks:
            hooks.append(Hook(site, before, int.from_bytes(after, "little") & ~1, pointer=True))
        elif after.startswith(bytes.fromhex("dff8")):
            offset = 4 if site % 4 == 0 else 6
            target = struct.unpack_from("<I", after, offset)[0] & ~1
            hooks.append(Hook(site, before, target, fallback=plan.resident_fallbacks.get(site, 0)))
        else:
            raise ValueError(f"Unclassified feature edit at {site:#x}: {edit.name}")
    if set(group) != set(expected_group_edits) or set(ram) != set(ram_edits):
        raise ValueError("Unexpected group or initialized data layout")
    if state_size is None or not 0 < state_size <= 64 or state_size % 4:
        raise ValueError("Unexpected feature state extent")

    literals = {site: group[site] for site in GROUP_LITERALS if site in group}
    instructions = {site: f".hword {group[site]};" for site in GROUP_COUNTS if site in group}
    for site, size in GROUP_READERS if group else ():
        before = stock.read(site, size)
        code = relocate(stock, site, before, literals=literals, instructions=instructions)
        target = plan.alloc(assemble(code, plan.address, 512))
        # Only the entry instruction window is replaced. The remainder belongs
        # to the native routine and keeps any other internal entry points.
        window = size if site < 0x104F0000 else 8
        hooks.append(Hook(site, before[:window], target))
    return sorted(hooks, key=lambda hook: hook.site), ram, state_size


def initializer(plan, ram, state_size, load_settings):
    """Preflight all native data before writing any pointer or mask."""
    checks, writes = [], []
    for address, (before, after) in sorted(ram.items()):
        if address == liveview_dual.MONITOR_RECT:
            for offset in range(0, len(before), 2):
                old, = struct.unpack_from("<H", before, offset)
                new, = struct.unpack_from("<H", after, offset)
                checks.append(f"{constant('r1', address + offset)} ldrh r2,[r1]; movw r3,#{old}; cmp r2,r3; bne reject;")
                writes.append(f"{constant('r1', address + offset)} movw r2,#{new}; strh r2,[r1];")
            continue
        for offset in range(0, len(before), 4):
            old, = struct.unpack_from("<I", before, offset)
            new, = struct.unpack_from("<I", after, offset)
            checks.append(f"{constant('r1', address + offset)} ldr r2,[r1]; "
                          f"{constant('r3', old)} cmp r2,r3; bne reject;")
            if address != 0xA1833E34 and address not in getattr(plan, "f2_ram_edits", ()):
                writes.append(f"{constant('r1', address + offset)} "
                              f"{constant('r2', new)} str r2,[r1];")
    # Start at the unfilled word immediately before the old state anchor.
    clear = f"{constant('r1', 0xA29F8FCC)} movs r0,#0; " + " ".join(
        f"str r0,[r1,#{offset}];" for offset in range(0, state_size, 4))
    return plan.alloc(assemble(" ".join([
        *checks, clear, *writes, "push {r4,lr};", invoke(load_settings),
        *([invoke(plan.og_entries["og_prepare"])] if hasattr(plan, "og_entries") else []),
        *([invoke(plan.photo_af_entries["z7_card_start_f2"])] if plan.af_module else []),
        "movs r0,#1; pop {r4,pc}; reject: movs r0,#0; bx lr;"
    ]), plan.address, 2048))


def loader_contract(hooks, ram, state_size, *, abi=ABI, module_base=MODULE, slots=SLOTS, frame_bytes=0,
                    staging_file_limit=None):
    if not 0 < len(hooks) <= slots:
        raise ValueError("Unexpected number of card dispatch slots")
    fields = [
        struct.pack("<II", abi, state_size),
        *(struct.pack("<5I", hook.site, len(hook.stock), hook.pointer,
                      hook.enabled_by - module_base if abi != ABI and hook.enabled_by else hook.enabled_by,
                      hook.fallback) + hook.stock
          for hook in hooks),
        *(struct.pack("<II", address, len(before)) + before for address, (before, _) in sorted(ram.items())),
    ]
    if frame_bytes:
        # Reject a module expecting a larger snapshot than this loader reserves.
        fields.append(struct.pack("<4sI", b"HOLD", frame_bytes))
    if staging_file_limit is not None:
        fields.append(struct.pack("<4sII", b"LOAD", slots, staging_file_limit))
    digest = hashlib.sha256(b"".join(fields)).digest()
    # The packed compatibility ID has a fixed prefix. Keep the full digest
    # for reporting and for checking that alternate links use the same contract.
    contract = CONTRACT_MAGIC + digest[len(CONTRACT_MAGIC):] + struct.pack("<I", len(hooks))
    return contract, digest


def module_image(plan, hooks, ram, state_size, contract, clang, lld, *, abi=ABI):
    load_settings = compile_settings(plan, clang, lld)
    init = initializer(plan, ram, state_size, load_settings)
    grid = hex(plan.card_preferences[grid_native_z7.RAW])
    name = TEXT_SETTINGS_NAME if plan.af_module else SETTINGS_NAME
    plan.features["card_settings"] = dict(file=name, size=None if plan.af_module else 32, load=hex(load_settings),
                                          save=hex(plan.card_save), grid=grid)
    plan.features["grid"].update(choice_persistence=name, state=grid, state_bytes=4)
    plan.features["grid_native"].update(raw_scalar=grid, stock_scalar=hex(grid_native_z7.RAW))
    base = plan.module_base
    code_offset = HEADER + 4 * plan.slots
    offsets = [hook.target - base for hook in hooks]
    if any(not code_offset <= offset < plan.address - base or offset % 4 for offset in offsets):
        raise ValueError("A feature entry lies outside card code")
    table = struct.pack(f"<{plan.slots}I", *offsets, *([0] * (plan.slots - len(hooks))))
    header = struct.pack("<4sHHIII32s12x", b"Z7AP", abi, HEADER,
                         len(table) + len(plan.tail), len(hooks), init - base, contract[:DIGEST_SIZE])
    return header + table + plan.tail


def package(plan, hooks, ram, state_size, contract, clang, lld):
    return seal(module_image(plan, hooks, ram, state_size, contract, clang, lld))


def seal(content, *, limit=MAX_FILE):
    if len(content) + DIGEST_SIZE > limit:
        raise ValueError(f"Card module requires {len(content) + DIGEST_SIZE} bytes, limit is {limit}")
    return content + hashlib.sha256(content).digest()
