"""Attach the opt-in JPEG diagnostic to the resident loader's dispatch table."""

from dataclasses import replace
from pathlib import Path
import struct
import subprocess
import tempfile

from ..assembly import assemble, invoke
from .grid_z7 import tail

FILE_NAME = "Z7JPG.LOG"
CAPACITY, RECORD_BYTES = 64, 64
MAGIC, VERSION, FOOTER = 0x474C375A, 2, 0x444E4537
HEADER = struct.Struct("<8I")
SITES = (
    (0x100A2FE6, "2de9f041012605460021", "submit", "mov r1,r4; mov r2,lr;"),
    (0x100A2F96, "10b5d1f8dc000c46b0b1", "complete", "mov r0,r1;"),
    (0x1026FB52, "8e486946801e0ff0b8fe", "saved", "mov r0,r10; mov r1,r8; mov r2,r9;"),
    (0x1026FD2A, "5845804601d0032507e0", "object_write", "mov r1,r10; mov r2,r9; add r3,sp,#40;"),
    (0x1026FDD4, "28b1584501d1022608e0", "direct_write", "mov r1,r9; mov r2,r4; add r3,sp,#40;"),
)


AREA_SITES = (
    (0x1023B83A, "d6f8e81000220b1820691146", "preview", "ldr r1,[sp,#28]; mov r2,r6; mov r3,r4;"),
    (0x10241698, "70b51c460b4605461146", "plane", "str r2,[sp]; mov r2,lr;"),
    (0x10124458, "2de9fc5f4ff0000b", "still_entry", "str lr,[sp];"),
    (0x10124C5A, "2de9f04100250f461c210446", "secondary", "str lr,[sp];"),
    (0x10124A3E, "514695f87001bef009fa", "still", "mov r0,r4; ldr r1,[sp,#28]; mov r2,r10;"),
)


def blank_log():
    return (HEADER.pack(MAGIC, VERSION, RECORD_BYTES, CAPACITY, 0, 0, 0, 0) +
            bytes(CAPACITY * RECORD_BYTES) + struct.pack("<2I", FOOTER, ~FOOTER & 0xffffffff))


def compile_recorder(plan, clang, lld, sites):
    names = (*(name for _, _, name, _ in sites), "export")
    area_flags = []
    if getattr(plan, "xpan_observe", False):
        area_flags = [f"-DTRACE_AREA={plan.xpan_area:#x}", f"-DTRACE_ENABLE={plan.wifi_5ghz+12:#x}"]
    directory_size = 4 * (len(names) + 1)
    start = plan.address
    source = Path(__file__).parents[1] / "jpeg_trace.c"
    with tempfile.TemporaryDirectory(prefix="z7-jpeg-trace-") as temporary:
        directory = Path(temporary)
        obj, layout, binary = (directory / f"trace.{ext}" for ext in ("o", "ld", "bin"))
        entries = " ".join(f"LONG(trace_{name} & ~1);" for name in names)
        layout.write_text(f"""ENTRY(trace_submit)
SECTIONS {{
 . = {start:#x};
 .entries : {{ {entries} LONG(trace_state_end); }}
 .text : {{ *(.text*) *(.rodata*) }}
 .bss (NOLOAD) : {{ *(.bss*) . = ALIGN(4); trace_state_end = .; }}
 /DISCARD/ : {{ *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.ARM.attributes*) }}
}}
""", encoding="ascii")
        subprocess.run([clang, "--target=arm-none-eabi", "-mcpu=cortex-a15", "-mthumb",
                        "-mfloat-abi=soft", "-Os", "-ffreestanding", "-fno-builtin",
                        "-Wall", "-Wextra", "-Werror", *area_flags, "-c", source, "-o", obj], check=True)
        subprocess.run([lld, "-T", layout, "--oformat=binary", obj, "-o", binary], check=True)
        blob = binary.read_bytes()
    *addresses, state_end = struct.unpack_from(f"<{len(names) + 1}I", blob)
    code_end = start + len(blob)
    if not all(start + directory_size <= address < code_end and address % 2 == 0 for address in addresses):
        raise ValueError("Invalid JPEG recorder entry")
    if not code_end + CAPACITY * RECORD_BYTES <= state_end <= code_end + CAPACITY * RECORD_BYTES + 64:
        raise ValueError("Unexpected JPEG recorder state size")
    # NOLOAD storage must still be initialized by the card loader. Include
    # explicit zeros in the checked module, so following functions cannot alias it.
    plan.alloc(blob.ljust(state_end - start, b"\0"))
    return dict(zip(names, addresses, strict=True))


def install(plan, hooks, clang, lld):
    from ..card_plan import Hook, relocate

    sites = SITES + AREA_SITES if getattr(plan, "xpan_observe", False) else SITES
    functions = compile_recorder(plan, clang, lld, sites)

    def wrapper(function, arguments, continuation):
        # Align for C and preserve registers and flags seen by original code.
        # r5 carries APSR here. The frame and still probes read the saved r5 at sp+28.
        return plan.alloc(assemble(
            "push.w {r0-r5,r12,lr}; sub sp,#8; mrs r5,apsr;"
            f"{arguments} {invoke(function)} "
            "msr APSR_nzcvq,r5; add sp,#8; pop.w {r0-r5,r12,lr}; "
            + continuation, plan.address, 256))

    grid_enter = int(plan.features["grid"]["functions"]["enter"], 16)
    export_entry = wrapper(functions["export"], "", tail(grid_enter))
    if getattr(plan, "firmware_menu", False):
        export_callback = int(plan.features["grid"]["callbacks"], 16)
        plan.put(export_callback, struct.pack("<I", export_entry | 1))
        export_page = "h / Framing grid style"
    else:
        grid_hook, = [hook for hook in hooks if hook.pointer and hook.target == grid_enter]
        hooks = [replace(hook, target=export_entry) if hook == grid_hook else hook for hook in hooks]
        export_callback = grid_hook.site
        export_page = "d9"
    for site, prefix, name, arguments in sites:
        expected = bytes.fromhex(prefix)
        if plan.image.read(site, len(expected)) != expected:
            raise ValueError(f"Unexpected JPEG trace instruction window at {site:#x}")
        native = relocate(plan.image, site, expected)
        hooks.append(Hook(site, expected, wrapper(functions[name], arguments, native)))
    plan.features["jpeg_trace"] = {
        "file": FILE_NAME, "capacity": CAPACITY, "record_bytes": RECORD_BYTES,
        "export_page": export_page, "export_callback": hex(export_callback),
        "sites": {name: hex(site) for site, _, name, _ in sites},
        "recorder_functions": {name: hex(address) for name, address in functions.items()},
    }
    return sorted(hooks, key=lambda hook: hook.site)
