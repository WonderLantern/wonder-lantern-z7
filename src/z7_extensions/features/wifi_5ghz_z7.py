"""Use the Z30 US country request on the Z7's native Wi-Fi init path."""

from pathlib import Path
import struct
import subprocess
import tempfile

from ..assembly import assemble, constant, invoke

SETTINGS_SLOT = 29
PAGE, TITLE, CONTROL = 0x1C7A, 0x7A98, 0x7A99
CHOICES = (0x7A9A, 0x7A9B)
SITE = 0x102CE110
STOCK = bytes.fromhex("71489df800100838")
AP_SITE = 0x1030B7FA
AP_STOCK = bytes.fromhex("38b580210446def69afb")
AUX_SOURCE = 0x11BAD6A0
AUX_BASE = 0xA1000000
AP_TABLE = 0xA10D64F0
AUX_TTBR = 0xA11F8000


def install_menu(plan, settings, labels):
    from .iso_double_click_menu_z7 import _install_page

    labels[TITLE] = (0x291, "5GHz Wi-Fi (US)")
    pointer = plan.alloc(bytes(4))
    info, template = _install_page(
        plan, page=PAGE, label_id=TITLE, controls_ids=CHOICES, preference=plan.wifi_5ghz,
        on_marker=1, pointer=pointer, clear_gesture=False, defer_getter=True,
        choices=((0x7A83, "on", 1), (0x7A86, "off", 0)),
    )
    info.update(control=CONTROL, row=len(settings) + 2, preference=hex(plan.wifi_5ghz))
    settings.append((PAGE, TITLE, CONTROL, plan.wifi_5ghz, 0, 1, 0))
    plan.features["wifi_5ghz"] = dict(menu=info, default=False, country="US", revision=-1)
    return PAGE, pointer, template


def install_hook(plan):
    from ..card_plan import Hook, relocate

    if plan.image.read(SITE, len(STOCK)) != STOCK:
        raise ValueError("Unexpected Z7 Wi-Fi country request window")
    # The getter succeeded and left its record on the caller's stack. The
    # displaced instructions reload r0 and r1 and set the original flags.
    card_removed = plan.f2_options + 8 * 4
    code = f"""
        {constant('r0', card_removed)} ldr r0,[r0]; cbnz r0,original;
        ldr r0,[sp]; movw r1,#0x4141; cmp r0,r1; bne original;
        movw r0,#0x5355; str r0,[sp];
        mov.w r0,#-1; str r0,[sp,#4];
        original: {relocate(plan.image, SITE, STOCK)}
    """
    target = plan.alloc(assemble(code, plan.address, 96))
    plan.features["wifi_5ghz"].update(site=hex(SITE), target=hex(target))
    return Hook(SITE, STOCK, target, enabled_by=plan.wifi_5ghz)


def _compile_ap(clang, lld):
    source = Path(__file__).resolve().parents[1]
    flags = ["--target=arm-none-eabi", "-mthumb", "-mfloat-abi=soft", "-Os",
             "-ffreestanding", "-fno-builtin", "-Wall", "-Wextra", "-Werror"]
    with tempfile.TemporaryDirectory(prefix="z7-ap-") as temporary:
        work = Path(temporary)
        shim = work / "entry.S"
        shim.write_text(r"""
.syntax unified
.thumb
.section .wifi_entry,"ax",%progbits
.balign 4
control: .space 128
/* Thumb ADR can only point forward. Put a pointer to the start in r2
   using a local forward PC reference and a constant relative distance. */
.macro route name, handler
    .thumb_func
    .global \name
\name:
    adr r2, 1f
    ldr r3, 1f
    subs r2, r2, r3
    push {r3,lr}
    bl \handler
    pop {r3,pc}
    .balign 4
1:  .word 1b - control
.endm
route ap_entry, ap_start
route stop_entry, ap_stop
route radio_stop_entry, radio_stop
""", encoding="ascii")
        aux, entry, host = (work / name for name in ("aux.o", "entry.o", "host.o"))
        subprocess.run([clang, *flags, "-mcpu=arm926ej-s", "-fropi", "-c",
                        source / "wifi_ap_aux.c", "-o", aux], check=True)
        subprocess.run([clang, *flags, "-mcpu=arm926ej-s", "-c", shim, "-o", entry], check=True)

        def link(objects, base, sections):
            layout, binary = work / "link.ld", work / "link.bin"
            layout.write_text(f"""SECTIONS {{
 . = {base:#x};
 {sections}
 /DISCARD/ : {{ *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.ARM.attributes*) }}
}}""", encoding="ascii")
            subprocess.run([lld, "-T", layout, "--oformat=binary", *objects, "-o", binary], check=True)
            return binary.read_bytes()

        sections = """
 .meta : { LONG((ap_entry & ~1) - ADDR(.image)); LONG((stop_entry & ~1) - ADDR(.image));
           LONG((radio_stop_entry & ~1) - ADDR(.image)); }
 .image : { *(.wifi_entry) *(.text*) *(.rodata*) }
"""
        image = link((entry, aux), 0, sections)
        if image != link((entry, aux), 0x10000, sections):
            raise ValueError("Z7 wireless ARM926 code must be position independent")
        start, stop, shutdown = struct.unpack_from("<III", image)
        payload = image[12:]
        if not 128 <= start < stop < shutdown < len(payload):
            raise ValueError("Unexpected Z7 wireless ARM926 entries")
        subprocess.run([clang, *flags, "-mcpu=cortex-a15", "-fropi", f"-DAP_ENTRY={start}",
                        f"-DSTOP_ENTRY={stop}", f"-DRADIO_STOP_ENTRY={shutdown}", f"-DAUX_SIZE={len(payload)}",
                        "-c", source / "wifi_ap_host.c", "-o", host], check=True)
        publisher = link((host,), 0, ".text : { *(.text*) *(.rodata*) }")
        if publisher != link((host,), 0x10000, ".text : { *(.text*) *(.rodata*) }"):
            raise ValueError("Z7 wireless publisher must be position independent")
        return payload, publisher, start, stop, shutdown


def install_ap(plan, clang, lld):
    from ..card_plan import Hook, relocate
    if plan.image.read(AP_SITE, len(AP_STOCK)) != AP_STOCK:
        raise ValueError("Unexpected Z7 host hotspot window")
    address = AUX_SOURCE + AP_TABLE - AUX_BASE
    if plan.image.words(address - 8, 6) != (2, 0xA1071513, 3, 0xA1071743, 4, 0xA1071995):
        raise ValueError("Unexpected Z7 ARM926 hotspot routes")
    first, end = 0xA2A, 0xA92
    table = AUX_SOURCE + AUX_TTBR - AUX_BASE
    if plan.image.words(table + first * 4, end - first) != tuple(
            (section << 20) | 0xC12 for section in range(first, end)):
        raise ValueError("Unexpected Z7 ARM926 shared-heap mapping")
    auxiliary, publisher, start, stop, shutdown = _compile_ap(clang, lld)
    shared = plan.alloc(bytes(4))
    blob = plan.alloc(auxiliary)
    publish = plan.alloc(publisher)
    card_removed = plan.f2_options + 8 * 4
    target = plan.alloc(assemble(f"""
        push.w {{r0-r3,r12,lr}};
        {constant('r0', card_removed)} ldr r0,[r0]; cbnz r0,disabled;
        {constant('r2', plan.wifi_5ghz)} ldr r2,[r2]; b pass;
        disabled: movs r2,#0;
        pass: {constant('r0', shared)} {constant('r1', blob)} {invoke(publish)}
        pop.w {{r0-r3,r12,lr}};
        {relocate(plan.image, AP_SITE, AP_STOCK)}
    """, plan.address, 256))
    plan.features["wifi_5ghz"]["ap"] = dict(
        site=hex(AP_SITE), target=hex(target), publisher=hex(publish), state=hex(shared),
        image=hex(blob), image_bytes=len(auxiliary), ap_offset=start, stop_offset=stop,
        radio_stop_offset=shutdown, route=hex(AP_TABLE), bandwidth_mhz=20, camera_verified=False,
    )
    return Hook(AP_SITE, AP_STOCK, target)
