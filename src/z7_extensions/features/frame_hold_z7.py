"""Optional LCD and EVF frame hold for the C 3.80 photo display."""
from ..assembly import constant, invoke
from ..card_plan import Hook, relocate
from ..card_relocation import AF_STATE_BYTES
from .grid_z7 import tail
from .iso_double_click_menu_z7 import _assemble

FRAME_BYTES = 1024 * 682 * 3 // 2


def buffer_size(evf):
    return 1280 * 960 * 3 // 2 if evf else FRAME_BYTES


def install(plan, evf=False):
    if plan.image.words(0xA180122C, 2) != (0xA1801234, 0xA1801250):
        raise ValueError("Unexpected display controller table")
    plan.hold_evf = evf
    plan.hold_bytes = buffer_size(evf)
    if plan.image.words(0x106159F4, 4) != (0x20140110, 0x20142110, 0x20143110, 0x20141220):
        raise ValueError("Unexpected LCD plane controls")
    burst = hasattr(plan, "hpp_state")
    if burst:
        # C 3.80 property descriptors for self-timer, continuous and speed.
        for address, ram in ((0x114D0A1C, 0xA24E1B80), (0x114D0C0C, 0xA24E2E20),
                             (0x114D0C1C, 0xA24E2E24)):
            if plan.image.words(address, 3) != (7, 4, ram):
                raise ValueError("Unexpected release mode property")
    state = plan.alloc(bytes(40 if burst else 24))
    entry = plan.alloc(bytes(8))
    plan.hold_entries = {"frame_hold": entry}
    plan.hold_state = state
    hooks = []
    for site, expected in ((0x1024143A, "5cf82310d8f804000f50"),
                           (0x102416CC, "2de9f04101251646"),
                           (0x10241706, "2de9f047002706460c46")):
        stock = bytes.fromhex(expected)
        if plan.image.read(site, len(stock)) != stock:
            raise ValueError(f"Unexpected LCD writer at {site:#x}")
        if site == 0x1024143A:
            # Inside the layer loop, SP is 52 bytes below the entry SP.
            # Pass the controller offset separately from the plane command.
            alternate = "cmp.w r0,#0; beq image;" if evf else ""
            code = f"""
                ldr.w r1,[r12,r3,lsl #2]; ldr.w r0,[r8,#4];
                push.w {{r0-r4,r12,lr}};
                {constant('r2', 0x20140110)} cmp r1,r2; bne other;
                {alternate} cmp.w r0,#0x4000; bne other;
                image: mov r1,r0;
                mov r0,r7; {invoke(entry)} mov r4,r0; b write;
                other: mov r4,r7;
                write: ldr r0,[sp]; ldr r1,[sp,#4]; str r4,[r1,r0];
                pop.w {{r0-r4,r12,lr}}; {tail(site + len(stock))}
            """
        else:
            # A new video bank or a format change supersedes the held frame.
            check = "cmp r1,#1; bhi resume; cmp r2,#4; bhs resume;" if site == 0x102416CC else ""
            alternate = "cmp r3,#0; beq controller;" if evf else ""
            code = f"""
                push.w {{r0-r3,r12,lr}}; ldr r3,[r0,#4];
                {alternate} cmp.w r3,#0x4000; bne resume;
                controller: {check} mov r1,r3;
                movs r0,#2; {invoke(entry)}
                resume: pop.w {{r0-r3,r12,lr}};
                {relocate(plan.image, site, stock)}
            """
        hooks.append(Hook(site, stock, _assemble(plan, code)))
    plan.features["frame_hold"] = dict(sites=[hex(h.site) for h in hooks], output="LCD + EVF" if evf else "rear LCD",
                                       evf=evf, edge_marks=True,
                                       state=hex(state), frame_bytes=plan.hold_bytes,
                                       frame_offset=plan.af_display_state + AF_STATE_BYTES, camera_verified=False)
    if burst:
        plan.features["frame_hold"].update(mark_layer="NV12 + HUD fallback", modes=["H+", "H++"],
                                           enabled_by="burst_hpp")
    return hooks
