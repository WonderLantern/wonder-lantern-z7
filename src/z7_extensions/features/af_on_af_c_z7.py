"""Temporary focus-mode and focus-area overrides for the body AF-ON button."""

from .. import preferences
from ..assembly import assemble, constant, invoke, jump
from .grid_z7 import tail
from .iso_double_click_z7 import STATE as ISO_STATE

PRESET = "z7-inline-display-v4-af-on-af-c"
PROFILE = "display-v4-af-on-af-c"
STATE = ISO_STATE + 24
PAGE_POINTER = ISO_STATE + 20
PREFERENCE = 0xA24F2DCE
ON_MARKER = 0xC76D
CENTER_MARKER = 0xC76E
AF_ON_MASK = 0x00200000
AF_ON_HELD = 0x04
AF_ON_PRESSED = 0x10
FOCUS_MODE = 0x567
AF_S, AF_C = 1, 2
FOCUS_AREA = 0x568
PINPOINT, SINGLE_POINT = 0, 1


def _install_center(plan):
    # Keep track of the original area, the applied area plus one, and the
    # position lock. A failed area restore can be retried with the lock off.
    state = plan.alloc(bytes(12))
    handler = plan.alloc(assemble(f"""
        push {{r4-r8,lr}}; mov r6,r0;
        {constant('r4', state)} ldr r5,[r4,#4];
        ldr r0,[r6,#{AF_ON_HELD}]; tst r0,#{AF_ON_MASK}; beq restore;
        {constant('r0', preferences.address(plan, PREFERENCE))} ldrh r0,[r0];
        movw r1,#{CENTER_MARKER}; cmp r0,r1; bne restore;
        {invoke(0x10406238)} cbnz r0,restore;
        movw r0,#0x138d; {invoke(0x1015BA56)} cbnz r0,restore;
        cmp r5,#0; bne done;
        ldr r0,[r6,#{AF_ON_PRESSED}]; tst r0,#{AF_ON_MASK}; beq done;

        movw r0,#{FOCUS_MODE}; {invoke(0x104065A4)}
        cmp r0,#{AF_S}; beq pinpoint;
        cmp r0,#{AF_C}; bne done;
        movs r7,#{SINGLE_POINT}; b read_area;
        pinpoint: movs r7,#{PINPOINT};
        read_area: movw r0,#{FOCUS_AREA}; {invoke(0x104065A4)}
        cmp r0,#6; bhi done;
        mov r8,r0; cmp r0,r7; beq applied;
        movw r0,#{FOCUS_AREA}; mov r1,r7; {invoke(0x104065B0)}
        cmp r0,#1; bne done;
        applied:
        str.w r8,[r4]; adds r7,#1; str r7,[r4,#4];
        movs r0,#1; str r0,[r4,#8]; dmb ish;
        {invoke(0x103EAE66)} b done;

        restore:
        movs r0,#0; str r0,[r4,#8]; dmb ish;
        cmp r5,#0; beq done;
        movw r0,#{FOCUS_AREA}; {invoke(0x104065A4)}
        subs r5,#1; cmp r0,r5; bne clear;
        ldr r1,[r4]; cmp r0,r1; beq clear;
        movw r0,#{FOCUS_AREA}; {invoke(0x104065B0)}
        cmp r0,#1; bne done;
        clear: movs r0,#0; str r0,[r4,#4];
        done: pop {{r4-r8,pc}};
    """, plan.address, 512))

    # Native request types 2 and 3 move the point. Type 4 selects the native
    # center for the active area and uses the same AF engine and display update.
    site = 0x101674C8
    focus_lock = plan.alloc(assemble(f"""
        ldrb.w r0,[r5,#0x38];
        cmp r0,#2; beq movement;
        cmp r0,#3; bne original;
        movement: {constant('r1', state + 8)} ldr r1,[r1]; cbz r1,original;
        movs r0,#4; strb.w r0,[r5,#0x38];
        original: {constant('r1', 0xA18B60D0)} {constant('r11', 0xA2367DDC)}
        {tail(site + 10)}
    """, plan.address, 128))
    plan.edit(site, jump(site, focus_lock, 10), "Keep the temporary focus point centered",
              bytes.fromhex("bd49dff800b395f83800"))
    return dict(handler=hex(handler), state=hex(state), focus_lock=hex(focus_lock),
                preference_marker=hex(CENTER_MARKER), focus_area=hex(FOCUS_AREA),
                pinpoint=PINPOINT, single_point=SINGLE_POINT)


def install_input(plan):
    # The f2 and g2 AF-ON assignment properties select the native action
    # for this bank-zero button. The stock queue already forwards its edges.
    if (plan.image.words(0xA18160FC, 3) != (AF_ON_MASK, 2, 0x1050)
            or plan.image.words(0xA1816354, 3) != (AF_ON_MASK, 2, 0x107D)
            or not plan.image.words(0x10130130, 1)[0] & AF_ON_MASK
            or plan.image.words(0x114D3F2C, 7)
            != (8, 0x21, 0xA24F2DAC, 0x114DFF54, 7, 4, 0xA24F2DD0)
            or plan.image.words(0x114D19AC, 4)[:3] != (7, 4, 0xA24E33F4)):
        raise ValueError("Unexpected Z7 AF-ON switch, focus mode or settings padding")

    # The shooting task owns this state. Keep ownership until the original
    # settings service confirms the transition back to AF-S.
    code = f"""
        push {{r4-r6,lr}};
        mov r6,r0;
        {constant('r4', STATE)}
        ldr r5,[r4];
        ldr r0,[r6,#{AF_ON_HELD}]; tst r0,#{AF_ON_MASK}; beq restore;
        {constant('r0', preferences.address(plan, PREFERENCE))} ldrh r0,[r0];
        movw r1,#{ON_MARKER}; cmp r0,r1; bne restore;
        {invoke(0x10406238)} cmp r0,#0; bne restore;
        movw r0,#0x138d; {invoke(0x1015BA56)} cmp r0,#1; bne photo;
        movw r0,#0xb29; b mode_ready;
        photo: cmp r0,#0; bne restore; movw r0,#{FOCUS_MODE};
        mode_ready:
        cmp r5,#0; bne held;
        ldr r1,[r6,#{AF_ON_PRESSED}]; tst r1,#{AF_ON_MASK}; beq done;
        mov r5,r0; {invoke(0x104065A4)} cmp r0,#{AF_S}; bne done;
        mov r0,r5; movs r1,#{AF_C}; {invoke(0x104065B0)}
        cmp r0,#1; bne done; str r5,[r4]; b done;
        held: cmp r5,r0; beq done;
        restore:
        cmp r5,#0; beq done;
        mov r0,r5; {invoke(0x104065A4)} cmp r0,#{AF_C}; bne clear;
        mov r0,r5; movs r1,#{AF_S}; {invoke(0x104065B0)}
        cmp r0,#1; bne done;
        clear: movs r0,#0; str r0,[r4];
        done: pop {{r4-r6,pc}};
    """
    handler = plan.alloc(assemble(code, plan.address, 256))
    center = None
    if hasattr(plan, "card_preferences"):
        center = _install_center(plan)
        handler = plan.alloc(assemble(f"""
            push {{r4,lr}}; mov r4,r0; {invoke(handler)}
            mov r0,r4; pop.w {{r4,lr}}; {tail(int(center['handler'], 16))}
        """, plan.address, 64))
    plan.features["af_on_af_c"] = dict(
        handler=hex(handler), state=hex(STATE), switch_bank=0, switch_mask=hex(AF_ON_MASK),
        focus_mode={"photo": hex(FOCUS_MODE), "movie": "0xb29", "af_s": AF_S, "af_c": AF_C},
    )
    if center is not None:
        plan.features["af_on_af_c"]["center"] = center
    return handler
