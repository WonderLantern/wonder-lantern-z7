"""Build the resident Z7 card loader and its stock-path dispatchers."""

import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile

from .assembly import assemble, branch_w, constant as c, invoke as call, jump
from .card_plan import ABI, HEADER, MAX_FILE, MODULE, WORKSPACE, relocate
from .features import grid_z7
from .features.grid_z7 import tail
from .plan import Plan

CARD_NAME = "Z7APP.BIN"
CARD_PATH = b"A:\\Z7APP.BIN\0"
STATE = 0xA1833558
READY, BUSY, ACTIVE = 1, 2, 3
OPEN, READ, CLOSE, RAW_CLOSE = 0x102D8566, 0x102D86D8, 0x102D85F2, 0x1027BFCC
PATH, CLEAR, SUCCESS = 0x102D8562, 0x10170A80, 0x04390080
EVENT_MAP, STOCK_CALLBACK = 0x112E7CFC, 0x10404F88
AUTO_SITE, CLOCK = 0x10430256, 0x101F50CC
AUTO_ATTEMPTS, AUTO_INTERVAL = 8, 500
SHORT_VENEERS, SHORT_VENEER_COUNT = 0x1002D840, 6


def verifier_code(address, clang, lld):
    with tempfile.TemporaryDirectory(prefix="z7-app-verify-") as temporary:
        work = Path(temporary)
        objects = []
        for filename in ("card_check.c", "card_sha256.c"):
            obj = work / (filename + ".o")
            subprocess.run([clang, "--target=arm-none-eabi", "-mcpu=cortex-a15",
                            "-mthumb", "-mfloat-abi=soft", "-Os", "-ffreestanding", "-fno-builtin",
                            "-Wall", "-Wextra", "-Werror",
                            f"-DCARD_ABI={ABI}", "-c", Path(__file__).with_name(filename),
                            "-o", obj], check=True)
            objects.append(obj)
        layout = work / "verify.ld"
        layout.write_text(f"""ENTRY(check_module)
SECTIONS {{
 . = {address:#x};
 .text : {{ *card_check.c.o(.text.check) *(.text*) }}
 .rodata : {{ *(.rodata*) }}
 /DISCARD/ : {{ *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.ARM.attributes*) }}
}}
""")
        binary = work / "verify.bin"
        subprocess.run([lld, "-T", layout, "--oformat=binary",
                        *objects, "-o", binary], check=True)
        return binary.read_bytes()


def build_loader(stock, hooks, contract_data, clang, lld, *, resident=None):
    plan = Plan(stock) if resident is None else resident
    image = plan.image
    if (image.read(STATE, 4) != bytes(4)
            or image.read(STOCK_CALLBACK, 2) != bytes.fromhex("7047")
            or image.words(0x11307AF4 + 28 * 4, 1) != (EVENT_MAP,)):
        raise ValueError("Unexpected stock state or d9 activation event table")

    state = STATE
    auto_state = WORKSPACE
    heap_end = auto_state + 64
    verifier = plan.alloc(verifier_code(plan.address, clang, lld))
    contract = plan.alloc(contract_data)
    filename = plan.alloc(CARD_PATH)
    functions = {}

    def add(name, code):
        address = plan.alloc(assemble(code, plan.address, 2048))
        functions[name] = hex(address)
        return address

    initialize = add("initialize", f"""
        {c('r1', state)} movs r0,#{READY}; str r0,[r1];
        {c('r1', auto_state)} movs r0,#0; str r0,[r1]; str r0,[r1,#4]; str r0,[r1,#8];
        str r0,[r1,#16]; str r0,[r1,#20]; str r0,[r1,#24]; str r0,[r1,#28];
        str r0,[r1,#32]; str r0,[r1,#36]; str r0,[r1,#40]; str r0,[r1,#44];
        {c('r1', grid_z7.CURSOR)} {c('r0', heap_end)} str r0,[r1];
        {c('r0', MODULE)} pop.w {{r4,lr}}; {tail(0x101E3BB8)}
    """)
    load = add("load", f"""
        push {{r4-r8,lr}}; sub sp,#48; {c('r4', state)}
        claim: ldrex r0,[r4]; cmp r0,#{READY}; bne done_exclusive;
        movs r0,#{BUSY}; strex r1,r0,[r4]; cmp r1,#0; bne claim; dmb ish;
        mov r0,sp; movs r1,#48; {call(CLEAR)}
        mvn r0,#0; str r0,[sp,#8];
        mov r0,sp; {c('r1', filename)} {call(PATH)}
        mov r0,sp; movs r1,#0; movs r2,#0; {call(OPEN)}
        ldr r8,[sp,#8]; {c('r5', SUCCESS)} cmp r0,r5; bne open_error;
        mov r0,sp; {c('r1', MODULE)} {c('r2', MAX_FILE + 1)}
        add r3,sp,#40; {call(READ)} mov r6,r0;
        mov r0,sp; {call(CLOSE)} cmp r0,r5; bne raw_close;
        cmp r6,r5; bne retry;
        {c('r7', MODULE)} mov r0,r7; ldr r1,[sp,#40]; {c('r2', contract)}
        {call(verifier)} cmp r0,#1; bne retry;

        mov r0,r7; {c('r1', auto_state)}
        clean: mcr p15,0,r0,c7,c11,1; adds r0,#32; cmp r0,r1; blo clean;
        dsb ish; movs r0,#0; mcr p15,0,r0,c7,c1,0; dsb ish; isb;

        ldr r2,[r7,#16]; add r2,r2,r7; orr r2,r2,#1; blx r2;
        cmp r0,#1; bne retry;
        movs r0,#{ACTIVE}; b publish;

        open_error: cmp r8,#0; blt retry;
        mov r0,sp; {call(CLOSE)} cmp r0,r5; beq retry;
        raw_close: cmp r8,#0; blt retry; mov r0,r8; {call(RAW_CLOSE)}
        cmp r0,#0; beq retry;
        movs r0,#0; b publish;
        retry: movs r0,#{READY};
        publish: dmb ish; str r0,[r4]; b done;
        done_exclusive: clrex;
        done: add sp,#48; pop {{r4-r8,pc}};
    """)
    activation_registers = "{r0-r5,r12,lr}"
    activate = add("activate", f"""
        push.w {activation_registers}; mrs r4,apsr; {call(load)}
        msr APSR_nzcvq,r4; pop.w {{r0-r5,r12,pc}};
    """)

    # Run from the native shooting-monitor battery draw, like the widget entry
    # in the reference project. Do not read media from the early heap hook.
    auto = add("auto", f"""
        push.w {{r0-r5,r12,lr}}; sub sp,#8; mrs r4,apsr;
        {c('r0', state)} ldr r0,[r0]; cmp r0,#{READY}; bne done;
        {c('r5', auto_state)} ldr r0,[r5]; cmp r0,#{AUTO_ATTEMPTS}; bhs done;
        mov r0,sp; {call(CLOCK)}
        ldr r1,[sp,#4]; ldr r0,[r5]; cbz r0,attempt;
        ldr r2,[r5,#4]; subs r2,r1,r2; cmp.w r2,#{AUTO_INTERVAL}; blo done;
        attempt: str r1,[r5,#4]; adds r0,#1; str r0,[r5]; {call(load)}
        done: msr APSR_nzcvq,r4; add sp,#8; pop.w {{r0-r5,r12,pc}};
    """)
    if not any(hook.site == AUTO_SITE and not hook.pointer for hook in hooks):
        raise ValueError("Shooting monitor startup dispatch is missing")

    plan.edit(grid_z7.HEAP_SITE, jump(grid_z7.HEAP_SITE, initialize, 12),
              "Reserve card module RAM", grid_z7.HEAP_EXPECTED)
    for index, event in ((5, 0x239), (8, 0x252), (10, 0x25F)):
        entry = EVENT_MAP + index * 16
        found, original, _, destination = image.words(entry, 4)
        if (found, original, destination) != (event, STOCK_CALLBACK | 1, grid_z7.PAGE):
            raise ValueError("Unexpected native navigation event")
        plan.edit(entry + 4, struct.pack("<I", activate | 1), "Try card module before entering d9")

    veneers_used = 0
    for slot, hook in enumerate(hooks):
        if hook.fallback:
            stock_code = tail(hook.fallback)
        elif hook.pointer:
            stock_code = tail(struct.unpack("<I", hook.stock)[0])
        else:
            stock_code = relocate(image, hook.site, hook.stock)
        auto_prefix = f"push.w {{r12,lr}}; {call(auto)} pop.w {{r12,lr}};" if hook.site == AUTO_SITE else ""
        preference = (f"{c('r2', hook.enabled_by)} ldr r3,[r2]; cmp r3,#1; bne original;"
                      if hook.enabled_by else "")
        target = add(f"dispatch_{hook.site:08x}", f"""
            {auto_prefix}
            sub sp,#12; str r2,[sp]; str r3,[sp,#4]; mrs r3,apsr; str r3,[sp,#8];
            {c('r2', state)} ldr r2,[r2]; cmp r2,#{ACTIVE}; bne original;
            dmb ish; isb; {preference}
            {c('r2', MODULE)} ldr r3,[r2,#{HEADER + 4 * slot}];
            add r3,r3,r2; orr r3,r3,#1;
            ldr r2,[sp,#8]; msr APSR_nzcvq,r2; str r3,[sp,#8]; pop {{r2,r3,pc}};
            original: ldr r3,[sp,#8]; msr APSR_nzcvq,r3; pop {{r2,r3}}; add sp,#4;
            {stock_code}
        """)
        if hook.pointer:
            replacement = struct.pack("<I", target | 1)
        elif len(hook.stock) == 4:
            if veneers_used == SHORT_VENEER_COUNT:
                raise ValueError("No room for a short card dispatch veneer")
            veneer = SHORT_VENEERS + 8 * veneers_used
            veneers_used += 1
            plan.edit(veneer, jump(veneer, target), "Short card dispatch veneer", bytes(8))
            replacement = branch_w(hook.site, veneer)
        else:
            replacement = jump(hook.site, target, len(hook.stock))
        plan.edit(hook.site, replacement, "Dispatch to validated card module", hook.stock)

    eg, report = plan.finish()
    report.update(preset=f"z7-card-abi{ABI}-experimental", main_payload_sha256=hashlib.sha256(eg[:-2]).hexdigest(),
                  loader_functions=functions, module_base=hex(MODULE), verifier=hex(verifier),
                  contract_address=hex(contract), state_address=hex(state),
                  auto_load=dict(site=hex(AUTO_SITE), retry_ram=hex(auto_state),
                                 attempts=AUTO_ATTEMPTS, retry_ms=AUTO_INTERVAL))
    return eg, report
