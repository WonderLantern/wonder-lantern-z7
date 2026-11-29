"""Show the CPU lens focal length using the Z7 shooting display's mm widget."""

import struct

from .. import preferences
from ..assembly import assemble, constant, invoke, jump
from .focal_length_menu_z7 import DETAILED, OFF, PREFERENCE
from .grid_z7 import tail


STATE = 0xA29F8FEC
WIDGET = 0xA182844C
WIDGET_ID = 0x32
FOCAL_GETTER = 0x1034231A
DISP = 0xA201D65A
UPDATE = 0x1036F39A
UPDATE_WINDOW = bytes.fromhex("3220f9f754ffbde8f041")
DRAW_SLOT = 0x1064C744
STOCK_DRAW = 0x102F6BF6
# Zero delegates to Nikon. Positive values carry the current focal length.
HIDDEN = 0xFFFFFFFF


def install(plan):
    image = plan.image
    if (image.words(0x1064D610 + 4 * WIDGET_ID, 1) != (WIDGET,)
            or image.words(WIDGET + 0x28, 2) != (3, 0xA18283BC)
            or image.words(0x114D677C, 4) != (6, 4, 0xA24E25A8, 0x114D9FC0)
            or image.read(FOCAL_GETTER, 26).hex() != "10b5fff78cfa002806d041f60140bcf099fa00eb8000400010bd"):
        raise ValueError("Unexpected Z7 focal property or shooting widget")

    # A valid CPU reading makes d12 own the mm element while visible or
    # hidden. This also suppresses a pending native draw in the hidden modes.
    update = plan.alloc(assemble(f"""
        movs r0,#{WIDGET_ID}; {invoke(0x10369248)}
        {constant('r6', STATE)} ldr r7,[r6];
        cbz r0,read_focal;
        movs r0,#0; str r0,[r6]; b done;
        read_focal:
        {constant('r5', WIDGET)} ldr r5,[r5,#0x2c];
        {invoke(FOCAL_GETTER)}
        {constant('r1', 400000)} cmp r0,r1; bhi unavailable;
        cmp r0,#100; blo unavailable;
        {constant('r2', preferences.address(plan, PREFERENCE))} ldrb r2,[r2]; cmp r2,#{OFF}; beq hidden;
        {constant('r1', DISP)} ldrb r1,[r1];
        cmp r1,#4; beq hidden; cmp r1,#5; bhi hidden;
        cmp r2,#{DETAILED}; bne visible; cmp r1,#0; bne hidden;
        visible: str r0,[r6];
        ldrb r2,[r5,#0x61]; cmp r2,#1; bne show;
        cmp r0,r7; beq done;
        show: movs r0,#1; b dirty;

        hidden: mov.w r1,#-1; str r1,[r6]; movs r0,#0;
        ldrb r2,[r5,#0x61]; cmp r2,#0; bne dirty;
        cmp r1,r7; beq done; b dirty;

        /* Re-establish Nikon's fallback when our CPU value disappears. */
        unavailable: movs r0,#0; str r0,[r6]; cbz r7,done;
        {invoke(0x10367C8A)} cbnz r0,dirty;
        {constant('r1', 0xA201D4D0)}
        ldrb r2,[r1,#0xac]; cbz r2,dirty;
        ldr r2,[r1,#0xb0]; cbz r2,dirty;
        ldrb r2,[r1,#0x135]; cmp r2,#0; beq show;
        cmp r2,#2; beq show;
        dirty: strb r0,[r5,#0x61];
        movs r0,#1; strb r0,[r5,#0x60];
        done: pop.w {{r4-r8,lr}}; {tail(UPDATE + len(UPDATE_WINDOW))}
    """, plan.address, 384))
    plan.edit(UPDATE, jump(UPDATE, update, len(UPDATE_WINDOW)),
              "Update focal length in the native shooting widget", UPDATE_WINDOW)

    integer_format = plan.alloc(b"%umm\0")
    decimal_format = plan.alloc(b"%u.%umm\0")
    draw = plan.alloc(assemble(f"""
        {constant('r12', STATE)} ldr r12,[r12];
        cmp r12,#0; beq stock;
        bgt visible; bx lr;
        visible:
        push.w {{r4-r6,lr}}; sub sp,#16;
        movs r0,#100; udiv r2,r12,r0; mls r3,r2,r0,r12;
        movs r0,#10; udiv r3,r3,r0;
        {constant('r1', integer_format)} cbz r3,format;
        {constant('r1', decimal_format)}
        format: add r0,sp,#4; {invoke(0x101709A8)}
        {constant('r4', WIDGET)} ldr r4,[r4,#0x2c];
        ldrb r0,[r4,#0x61]; cmp r0,#1; bne return;
        movs r0,#{WIDGET_ID}; movs r1,#2; {invoke(0x102F2B8C)}
        {constant('r0', 0xA18237C6)} ldrb r0,[r0]; cmp r0,#2; beq alternate;
        movs r0,#1; b text;
        alternate: movw r0,#0x2f6;
        text: str r0,[sp];
        movs r0,#0x13; movs r1,#{WIDGET_ID}; movs r2,#2; add r3,sp,#4;
        {invoke(0x102F32AE)}
        return: add sp,#16; pop.w {{r4-r6,pc}};
        stock: {tail(STOCK_DRAW)}
    """, plan.address, 256))
    plan.edit(DRAW_SLOT, struct.pack("<I", draw | 1),
              "Render live focal length with the native mm text style",
              struct.pack("<I", STOCK_DRAW | 1))

    # The transition path also uses the selected DISP mask to decide whether
    # to wipe the element. Keep every live-view bit while the extension owns it.
    mask_site = 0x102F280C
    mask_window = bytes.fromhex("022d0c583d480078")
    mask = plan.alloc(assemble(f"""
        ldr r4,[r1,r0]; cmp r5,#{WIDGET_ID}; bne stock_mask;
        {constant('r12', STATE)} ldr r12,[r12];
        cmp r12,#0; ble stock_mask;
        movw r12,#0xfff; orr r4,r4,r12;
        stock_mask: cmp r5,#2;
        {constant('r0', 0xA201D4D0)} ldrb r0,[r0];
        {tail(mask_site + len(mask_window))}
    """, plan.address, 96))
    plan.edit(mask_site, jump(mask_site, mask, len(mask_window)),
              "Keep the focal element during live-view DISP changes", mask_window)
    plan.features["focal_length"] = dict(
        property="0x1C01", native_getter=hex(FOCAL_GETTER), native_unit="0.01 mm",
        widget=hex(WIDGET_ID), element=2, update=hex(update), draw=hex(draw), state=hex(STATE),
        hidden_state=hex(HIDDEN), cpu_lenses="PZ and non-PZ",
        live_view_disp=[0, 1, 2, 3, 5], detailed_disp=0,
    )
