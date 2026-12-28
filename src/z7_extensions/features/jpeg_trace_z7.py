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
MAGIC, VERSION, FOOTER = 0x474C375A, 1, 0x444E4537
HEADER = struct.Struct("<8I")
SITES = (
    (0x100A2FE6, "2de9f041012605460021", "submit", "mov r1,r4; mov r2,lr;"),
    (0x100A2F96, "10b5d1f8dc000c46b0b1", "complete", "mov r0,r1;"),
    (0x1026FB52, "8e486946801e0ff0b8fe", "saved", "mov r0,r10; mov r1,r8; mov r2,r9;"),
)


def blank_log():
    return (HEADER.pack(MAGIC, VERSION, RECORD_BYTES, CAPACITY, 0, 0, 0, 0) +
            bytes(CAPACITY * RECORD_BYTES) + struct.pack("<2I", FOOTER, ~FOOTER & 0xffffffff))


def compile_recorder(plan, clang, lld):
    names = ("submit", "complete", "saved", "export")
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
                        "-Wall", "-Wextra", "-Werror", "-c", source, "-o", obj], check=True)
        subprocess.run([lld, "-T", layout, "--oformat=binary", obj, "-o", binary], check=True)
        blob = binary.read_bytes()
    *addresses, state_end = struct.unpack_from("<5I", blob)
    code_end = start + len(blob)
    if not all(start + 20 <= address < code_end and address % 2 == 0 for address in addresses):
        raise ValueError("Invalid JPEG recorder entry")
    if not code_end + CAPACITY * RECORD_BYTES <= state_end <= code_end + CAPACITY * RECORD_BYTES + 64:
        raise ValueError("Unexpected JPEG recorder state size")
    # NOLOAD storage must still be initialized by the card loader. Include
    # explicit zeros in the checked module, so following functions cannot alias it.
    plan.alloc(blob.ljust(state_end - start, b"\0"))
    return dict(zip(names, addresses, strict=True))


def install(plan, hooks, clang, lld):
    from ..card_plan import Hook, relocate

    functions = compile_recorder(plan, clang, lld)

    def wrapper(function, arguments, continuation):
        # Align for C and preserve registers and flags seen by original code.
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
    for site, prefix, name, arguments in SITES:
        expected = bytes.fromhex(prefix)
        if plan.image.read(site, len(expected)) != expected:
            raise ValueError(f"Unexpected JPEG trace instruction window at {site:#x}")
        native = relocate(plan.image, site, expected)
        hooks.append(Hook(site, expected, wrapper(functions[name], arguments, native)))
    plan.features["jpeg_trace"] = {
        "file": FILE_NAME, "capacity": CAPACITY, "record_bytes": RECORD_BYTES,
        "export_page": export_page, "export_callback": hex(export_callback),
        "sites": {name: hex(site) for site, _, name, _ in SITES},
        "recorder_functions": {name: hex(address) for name, address in functions.items()},
    }
    return sorted(hooks, key=lambda hook: hook.site)
