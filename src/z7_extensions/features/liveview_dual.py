"""Native histogram eligibility, visibility and monitor drawing for the Z7."""
import struct

from ..assembly import assemble, constant, jump
from ..thumb import Thumb
from .grid_z7 import tail

MONITOR_RECT = 0xA18273DE
STOCK_MONITOR_BOUNDS = (475, 269, 675, 370)
# Z8 C 3.12 photo live-view resource 0x1e6f in the 720x480 layout.
MONITOR_BOUNDS = (466, 254, 628, 336)
ACTIVE_DRAW_SITE = 0x102F15A2
ACTIVE_DRAW_WINDOW = bytes.fromhex("bdf80c10bdf80800081a")
DRAW_RECT = 0x102F14C2
MONITOR_PUBLISH = 0x102F17A4

BACKGROUND = 0x2ED  # Native Z7 palette, black at 80% opacity.
GUIDES = 0x2D3  # Native Z7 90/255 gray.
FOREGROUND = 1

SPEC = {
    'gate': 0x103EBB6C,
    'gate_expected': bytes.fromhex('2e4810b5002490f88a01022812d1'),
    'widget_gate': 0x1036D58C,
    'widget_expected': bytes.fromhex('90f88a01022803d1'),
    'snapshot': 0xA201D4D0,
    'ldrb_cmp': '90f88a01 0228',
    'histogram': 0xA1827404,
    'binding': 0x1064D610 + 31 * 4,
    'masks_expected': (0x444,) * 6 + (0x440,) * 3,
    'masks_replacement': (0xCCC,) * 9,
    'video_stock_windows': (
        (0x10150770, bytes.fromhex('934b10330fe0019d')),
        (0x101506A6, bytes.fromhex('10d1')),
    ),
}


def gate_code(address, prologue, yes, no, snapshot, ldrb_cmp):
    a = Thumb(address)
    if prologue:
        a.emit('10b5 0024')  # Native push {r4,lr}; movs r4,#0.
        a.load(0, 'snapshot', snapshot)
    a.emit(ldrb_cmp)  # ldrb.w r0,[r0,#state]; cmp r0,#2.
    a.branch(0, 'accepted')
    a.emit('0328')
    a.branch(0, 'accepted')
    a.load(3, 'no', no | 1)
    a.emit('1847')
    a.label('accepted')
    a.load(3, 'yes', yes | 1)
    a.emit('1847')
    return a.finish()


def install_monitor_layout(plan):
    """Use a compact chart on output 0, keeping the native widget and sampling."""
    window = ACTIVE_DRAW_WINDOW
    site = ACTIVE_DRAW_SITE
    left, top, right, bottom = MONITOR_BOUNDS
    width, height = right - left, bottom - top
    inner_height = height - 2
    columns = (width - 2) // 2
    guide_step = (width - 2) // 4
    # The active native paint path has the 256 counts in r4, output selector
    # pointer in r5, scale in r8 and an eight-byte rect scratch area at sp.
    # The widget has already selected the correct rectangle and visibility.
    code = f"""
        ldrb r0,[r5]; cbz r0,monitor;
        ldrh.w r1,[sp,#12]; ldrh.w r0,[sp,#8]; subs r0,r1,r0;
        {tail(site + len(window))}
        monitor:
        {constant('r9', DRAW_RECT | 1)}
        movw r0,#{left}; movw r1,#{top}; movs r2,#{width}; movs r3,#{height};
        movw r12,#{BACKGROUND}; bl paint_rect;

        movs r6,#1;
        guide:
        movs r0,#{guide_step}; movw r1,#{left + 1}; mla r0,r0,r6,r1;
        movw r1,#{top}; movs r2,#1; movs r3,#{height};
        movw r12,#{GUIDES}; bl paint_rect;
        adds r6,#1; cmp r6,#4; bne guide;

        cmp r8,#0; beq frame;
        mov r10,r4; movs r6,#0; movs r7,#{columns};
        column:
        adds r0,r6,#1; lsls r0,#8; udiv r0,r0,r7;
        add.w r3,r10,r0,lsl #2;
        movs r0,#0;
        peak:
        ldr r1,[r4],#4; cmp r1,r0; it hi; movhi r0,r1;
        cmp r4,r3; blo peak;
        cbz r0,next_column;
        movs r3,#{inner_height}; muls r0,r3,r0; udiv r0,r0,r8;
        cmp r0,#1; it lo; movlo r0,#1;
        cmp r0,r3; it lo; movlo r3,r0;
        movw r1,#{bottom - 1}; subs r1,r1,r3;
        movw r0,#{left + 1}; add.w r0,r0,r6,lsl #1;
        movs r2,#2; mov.w r12,#{FOREGROUND}; bl paint_rect;
        next_column:
        adds r6,#1; cmp r6,r7; blo column;

        frame:
        movw r0,#{left}; movw r1,#{top}; movs r2,#{width}; movs r3,#1;
        movw r12,#{GUIDES}; bl paint_rect;
        movw r0,#{left}; movw r1,#{bottom - 1}; movs r2,#{width}; movs r3,#1;
        movw r12,#{GUIDES}; bl paint_rect;
        movw r0,#{left}; movw r1,#{top + 1}; movs r2,#1; movs r3,#{inner_height};
        movw r12,#{GUIDES}; bl paint_rect;
        movw r0,#{right - 1}; movw r1,#{top + 1}; movs r2,#1; movs r3,#{inner_height};
        movw r12,#{GUIDES}; bl paint_rect;
        {tail(MONITOR_PUBLISH)}

        paint_rect:
        strh.w r0,[sp]; strh.w r1,[sp,#2]; strh.w r2,[sp,#4]; strh.w r3,[sp,#6];
        mov r0,sp; mov r1,r12; bx r9;
    """
    target = plan.alloc(assemble(code, plan.address, 512))
    plan.edit(site, jump(site, target, len(window)), "Compact LCD histogram renderer", window)
    plan.edit(MONITOR_RECT, struct.pack("<4h", *MONITOR_BOUNDS), "Compact LCD histogram bounds",
              struct.pack("<4h", *STOCK_MONITOR_BOUNDS))
