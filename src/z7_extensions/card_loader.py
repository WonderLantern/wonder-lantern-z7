"""Build the resident Z7 card loader and its stock-path dispatchers."""

import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile

from .assembly import assemble, branch_w, constant as c, invoke as call, jump
from .card_plan import ABI, HEADER, MAX_FILE, MODULE, WORKSPACE, relocate
from .card_plan import RESIDENT_MENU_OFFSET, RESIDENT_NOTICE_OFFSET
from .card_relocation import DISPLAY_STATE, DISPLAY_STATE_BYTES, IMAGE_CAPACITY
from .card_relocation import AF_ABI, AF_SLOTS, AF_MAX_FILE, AF_DISPLAY_STATE, AF_STATE_BYTES
from .features import grid_z7
from .features.grid_z7 import tail
from .plan import Plan

CARD_NAME = "Z7APP.BIN"
CARD_PATH = b"A:\\Z7APP.BIN\0"
STATE = 0xA1833558
FULL_PRESS = 0xA18B89E4
RELEASE_REQUESTS = 0x10061574
READY, BUSY, ACTIVE = 1, 2, 3
OPEN, READ, CLOSE, RAW_CLOSE = 0x102D8566, 0x102D86D8, 0x102D85F2, 0x1027BFCC
PATH, CLEAR, SUCCESS = 0x102D8562, 0x10170A80, 0x04390080
EVENT_MAP, STOCK_CALLBACK = 0x112E7CFC, 0x10404F88
AUTO_SITE, CLOCK = 0x10430256, 0x101F50CC
AUTO_ATTEMPTS, AUTO_INTERVAL = 8, 500
SHORT_VENEERS, SHORT_VENEER_COUNT = 0x1002D840, 6
ALLOCATE, FREE = 0x1016FE38, 0x1016FE4A
CACHED_HEAP_START, CACHED_HEAP_END = 0xA2A50000, 0xA9200000
ACTIVE_IMAGE = WORKSPACE + 12


def verifier_code(address, clang, lld, abi=ABI, *, af_slots=AF_SLOTS, af_file_limit=AF_MAX_FILE, af_display_state=AF_DISPLAY_STATE):
    af = abi == AF_ABI
    with tempfile.TemporaryDirectory(prefix="z7-app-verify-") as temporary:
        work = Path(temporary)
        objects = []
        for filename in ("card_check.c", "card_sha256.c"):
            obj = work / (filename + ".o")
            subprocess.run([clang, "--target=arm-none-eabi", "-mcpu=cortex-a15",
                            "-mthumb", "-mfloat-abi=soft", "-Os", "-ffreestanding", "-fno-builtin",
                            "-Wall", "-Wextra", "-Werror",
                            f"-DCARD_ABI={abi}", f"-DCARD_DISPLAY_STATE={af_display_state if af else DISPLAY_STATE}",
                            f"-DCARD_DISPLAY_STATE_BYTES={AF_STATE_BYTES if af else DISPLAY_STATE_BYTES}",
                            *([f"-DCARD_SLOTS={af_slots}", f"-DCARD_MAX_FILE={af_file_limit}"] if af else []),
                            "-c", Path(__file__).with_name(filename),
                            "-o", obj], check=True)
            objects.append(obj)
        layout = work / "verify.ld"
        entries = ".entries : { LONG(check_module & ~1); LONG(move_module & ~1); }" if abi != ABI else ""
        layout.write_text(f"""ENTRY(check_module)
SECTIONS {{
 . = {address:#x};
 {entries}
 .text : {{ *card_check.c.o(.text.check) *(.text*) }}
 .rodata : {{ *(.rodata*) }}
 /DISCARD/ : {{ *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.ARM.attributes*) }}
}}
""")
        binary = work / "verify.bin"
        subprocess.run([lld, "-T", layout, "--oformat=binary",
                        *objects, "-o", binary], check=True)
        return binary.read_bytes()


def build_loader(stock, hooks, contract_data, clang, lld, *, resident=None, abi=ABI, frame_bytes=0,
                 af_slots=AF_SLOTS, af_file_limit=AF_MAX_FILE, af_display_state=AF_DISPLAY_STATE):
    plan = Plan(stock) if resident is None else resident
    image = plan.image
    if (image.read(STATE, 4) != bytes(4)
            or image.read(STOCK_CALLBACK, 2) != bytes.fromhex("7047")
            or image.words(0x11307AF4 + 28 * 4, 1) != (EVENT_MAP,)):
        raise ValueError("Unexpected stock state or d9 activation event table")

    state = STATE
    auto_state = WORKSPACE
    cached = abi != ABI
    af = abi == AF_ABI
    capacity = af_display_state + AF_STATE_BYTES + frame_bytes if af else IMAGE_CAPACITY
    file_limit = af_file_limit if af else MAX_FILE
    heap_end = auto_state + 64
    verifier_data = verifier_code(plan.address, clang, lld, abi, af_slots=af_slots, af_file_limit=af_file_limit, af_display_state=af_display_state)
    verifier = plan.alloc(verifier_data)
    if cached:
        verifier, move = struct.unpack_from('<II', verifier_data)
    contract = plan.alloc(contract_data)
    filename = plan.alloc(CARD_PATH)
    functions = {}

    def add(name, code):
        address = plan.alloc(assemble(code, plan.address, 2048))
        functions[name] = hex(address)
        return address

    initialize_extra = ""
    prepare = ""
    finish_image = ""
    discard = ""
    cache_end = c('r1', auto_state)
    frame = 56 if af else 48
    staging_init = "str r0,[sp,#48];" if af else ""
    initialize_staging = "movs r0,#0;" + staging_init if af else ""
    staging = "ldr r1,[sp,#48];" if af else c('r1', MODULE)
    verify_source = "ldr r7,[sp,#48];" if af else c('r7', MODULE)
    staging_setup = f"""
        {c('r0', file_limit + 1)} movs r1,#0; {call(ALLOCATE)} str r0,[sp,#48];
        cmp r0,#0; beq open_error;
    """ if af else ""
    release_staging = f"""
        ldr r0,[sp,#48]; cbz r0,no_staging;
        {call(FREE)} movs r0,#0; str r0,[sp,#48];
        no_staging:
    """ if af else ""
    if cached:
        initialize_extra = (f"str r0,[r1,#12]; str r0,[r1,#{RESIDENT_MENU_OFFSET}]; "
                            f"str r0,[r1,#{RESIDENT_NOTICE_OFFSET}];")
        prepare = f"""
            {c('r0', capacity + 0xffff)} movs r1,#0; {call(ALLOCATE)} movs r6,r0; beq retry;
            {c('r1', CACHED_HEAP_START)} cmp r6,r1; blo reject_image;
            movw r1,#0xffff; adds r7,r6,r1; bcs reject_image; lsrs r7,#16; lsls r7,#16;
            {c('r1', CACHED_HEAP_END - capacity)} cmp r7,r1; bhi reject_image;
            mov r0,r7; {staging} ldr r2,[sp,#40]; {call(move)};
        """
        cache_end = "ldr r1,[sp,#40]; add r1,r7;"
        if af:
            prepare += release_staging.replace("no_staging", "loaded_staging")
            cache_end = f"{c('r1', af_display_state + AF_STATE_BYTES)} add r1,r7;"
        finish_image = f"{c('r1', ACTIVE_IMAGE)} str r7,[r1];"
        discard = f"reject_image: mov r0,r6; {call(FREE)} b retry;"
    reject = 'reject_image' if cached else 'retry'
    if af:
        initialize_extra += "str r0,[r1,#56];"
    initialize = add("initialize", f"""
        {c('r1', state)} movs r0,#{READY}; str r0,[r1];
        {c('r1', auto_state)} movs r0,#0; str r0,[r1]; str r0,[r1,#4]; str r0,[r1,#8];
        str r0,[r1,#16]; str r0,[r1,#20]; str r0,[r1,#24]; str r0,[r1,#28];
        str r0,[r1,#32]; str r0,[r1,#36]; str r0,[r1,#40]; str r0,[r1,#44];
        {initialize_extra}
        {c('r1', grid_z7.CURSOR)} {c('r0', heap_end)} str r0,[r1];
        {c('r0', MODULE)} pop.w {{r4,lr}}; {tail(0x101E3BB8)}
    """)
    gate = ""
    if af:
        from .features.firmware_menu_z7 import MASTER_PREF, MASTER_ON

        gate = f"""
            {c('r0', MASTER_PREF)} ldrh r0,[r0]; movw r1,#{MASTER_ON};
            cmp r0,r1; bne done;
        """
    load = add("load", f"""
        push {{r4-r8,lr}}; sub sp,#{frame}; {c('r4', state)}
        {gate}
        claim: ldrex r0,[r4]; cmp r0,#{READY}; bne done_exclusive;
        movs r0,#{BUSY}; strex r1,r0,[r4]; cmp r1,#0; bne claim; dmb ish;
        mov r0,sp; movs r1,#48; {call(CLEAR)}
        {initialize_staging} mvn r0,#0; str r0,[sp,#8];
        mov r0,sp; {c('r1', filename)} {call(PATH)}
        mov r0,sp; movs r1,#0; movs r2,#0; {call(OPEN)}
        ldr r8,[sp,#8]; {c('r5', SUCCESS)} cmp r0,r5; bne open_error;
        {staging_setup}
        mov r0,sp; {staging} {c('r2', file_limit + 1)}
        add r3,sp,#40; {call(READ)} mov r6,r0;
        mov r0,sp; {call(CLOSE)} cmp r0,r5; bne raw_close;
        cmp r6,r5; bne retry;
        {verify_source} mov r0,r7; ldr r1,[sp,#40]; {c('r2', contract)}
        {call(verifier)} cmp r0,#1; bne retry;
        {prepare}

        mov r0,r7; {cache_end}
        clean: mcr p15,0,r0,c7,c11,1; adds r0,#32; cmp r0,r1; blo clean;
        dsb ish; movs r0,#0; mcr p15,0,r0,c7,c1,0; dsb ish; isb;

        ldr r2,[r7,#16]; add r2,r2,r7; orr r2,r2,#1; blx r2;
        cmp r0,#1; bne {reject};
        {finish_image}
        movs r0,#{ACTIVE}; b publish;

        open_error: cmp r8,#0; blt retry;
        mov r0,sp; {call(CLOSE)} cmp r0,r5; beq retry;
        raw_close: cmp r8,#0; blt retry; mov r0,r8; {call(RAW_CLOSE)}
        cmp r0,#0; beq retry;
        {release_staging.replace('no_staging', 'failed_staging')} movs r0,#0; b publish;
        {discard}
        retry: {release_staging} movs r0,#{READY};
        publish: dmb ish; str r0,[r4]; b done;
        done_exclusive: clrex;
        done: add sp,#{frame}; pop {{r4-r8,pc}};
    """)
    activation_registers = "{r0-r5,r12,lr}"
    activate = add("activate", f"""
        push.w {activation_registers}; mrs r4,apsr; {call(load)}
        msr APSR_nzcvq,r4; pop.w {{r0-r5,r12,pc}};
    """)

    if af:
        plan.put(plan.master_activate, jump(plan.master_activate, activate))

    # Run from the native shooting-monitor battery draw, like the widget entry
    # in the reference project. Do not read media from the early heap hook.
    attempts = 32 if af else AUTO_ATTEMPTS
    # Nikon combines the current release mask and the pending halfword.
    if af and image.read(RELEASE_REQUESTS, 10) != bytes.fromhex("f3498868098a08437047"):
        raise ValueError("Unexpected Z7 shutter request reader")
    skip_capture = f"""
        {c('r0', FULL_PRESS)} ldr r0,[r0]; cbnz r0,done;
        {call(RELEASE_REQUESTS)} cbnz r0,done;
    """ if af else ""
    auto = add("auto", f"""
        push.w {{r0-r5,r12,lr}}; sub sp,#8; mrs r4,apsr;
        {c('r0', state)} ldr r0,[r0]; cmp r0,#{READY}; bne done;
        {gate}
        {skip_capture}
        {c('r5', auto_state)} ldr r0,[r5]; cmp r0,#{attempts}; bhs done;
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
    if abi == ABI:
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
        if abi != ABI and hook.site == 0x103FCCC2:
            from .features.firmware_menu_z7 import CATEGORY_PAGE
            auto_prefix = f"""
                push.w {{r2,r3,r12,lr}}; mrs r2,apsr;
                cmp r0,#2; bne continue_lookup;
                movw r3,#{CATEGORY_PAGE}; cmp r1,r3; bne continue_lookup;
                msr APSR_nzcvq,r2; {call(activate)} b restore_lookup;
                continue_lookup: msr APSR_nzcvq,r2;
                restore_lookup: pop.w {{r2,r3,r12,lr}};
            """
        if cached:
            module = f"{c('r2', ACTIVE_IMAGE)} ldr r2,[r2];"
            preference = (f"ldr.w r3,[r2,#{hook.enabled_by - MODULE}]; cmp r3,#1; bne original;"
                          if hook.enabled_by else "")
        else:
            module = c('r2', MODULE)
            preference = (f"{c('r2', hook.enabled_by)} ldr r3,[r2]; cmp r3,#1; bne original;"
                          if hook.enabled_by else "")
        target = add(f"dispatch_{hook.site:08x}", f"""
            {auto_prefix}
            sub sp,#12; str r2,[sp]; str r3,[sp,#4]; mrs r3,apsr; str r3,[sp,#8];
            {c('r2', state)} ldr r2,[r2]; cmp r2,#{ACTIVE}; bne original;
            dmb ish; isb; {module if cached else ''} {preference} {module if not cached else ''}
            ldr r3,[r2,#{HEADER + 4 * slot}];
            add r3,r3,r2; orr r3,r3,#1;
            ldr r2,[sp,#8]; msr APSR_nzcvq,r2; str r3,[sp,#8]; pop {{r2,r3,pc}};
            original: ldr r3,[sp,#8]; msr APSR_nzcvq,r3; pop {{r2,r3}}; add sp,#4;
            {stock_code}
        """)
        if hook.pointer:
            replacement = struct.pack("<I", target | 1)
        elif len(hook.stock) == 4:
            if veneers_used == (16 if af else SHORT_VENEER_COUNT):
                raise ValueError("No room for a short card dispatch veneer")
            veneer = SHORT_VENEERS + 8 * veneers_used
            veneers_used += 1
            plan.edit(veneer, jump(veneer, target), "Short card dispatch veneer", bytes(8))
            replacement = branch_w(hook.site, veneer)
        else:
            replacement = jump(hook.site, target, len(hook.stock))
        plan.edit(hook.site, replacement, "Dispatch to validated card module", hook.stock)

    eg, report = plan.finish()
    report.update(preset=f"z7-card-abi{abi}-experimental", main_payload_sha256=hashlib.sha256(eg[:-2]).hexdigest(),
                  loader_functions=functions, module_base=hex(MODULE), verifier=hex(verifier),
                  contract_address=hex(contract), state_address=hex(state),
                  auto_load=dict(site=hex(AUTO_SITE), retry_ram=hex(auto_state),
                                 attempts=attempts, retry_ms=AUTO_INTERVAL))
    if cached:
        report.update(module_address_slot=hex(ACTIVE_IMAGE),
                      cached_heap=[hex(CACHED_HEAP_START), hex(CACHED_HEAP_END)])
    if af:
        report.update(card_file_limit=file_limit, cached_image_limit=capacity,
                      temporary_load_bytes=file_limit + 1, cached_allocation_bytes=capacity + 0xffff)
    return eg, report
