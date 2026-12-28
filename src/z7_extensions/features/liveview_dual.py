"""Native histogram eligibility, visibility and monitor drawing for the Z7."""
import struct

from ..assembly import assemble, constant, invoke, jump
from ..platform.z7_380 import I_MENU_STATE, SHOOTING_UI_STATE
from ..thumb import Thumb
from .grid_z7 import tail

MONITOR_RECT = 0xA18273DE
STOCK_MONITOR_BOUNDS = (475, 269, 675, 370)
# Keep the Z8 horizontal alignment and balance the gaps to the meter and ISO box.
MONITOR_BOUNDS = (466, 296, 628, 378)
ACTIVE_DRAW_SITE = 0x102F15A2
ACTIVE_DRAW_WINDOW = bytes.fromhex("bdf80c10bdf80800081a")
DRAW_RECT = 0x102F14C2
MONITOR_PUBLISH = 0x102F17A4
MONITOR_PAINT_RETURN = 0x102F17AA
MONITOR_WIDTH, MONITOR_HEIGHT = 720, 480
COMBINED_COLUMNS = 40

BACKGROUND = 0x2F2  # Stock Z7 live-view histogram background, black at 50% opacity.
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
    a.label('rejected')
    a.load(3, 'no', no | 1)
    a.emit('1847')
    a.label('accepted')
    a.load(0, 'shooting_ui_state', SHOOTING_UI_STATE)
    a.emit('0078')  # ldrb r0,[r0]
    a.emit(f'{I_MENU_STATE:02x}28')  # cmp r0,#I_MENU_STATE
    a.branch(0, 'rejected')
    a.load(3, 'yes', yes | 1)
    a.emit('1847')
    return a.finish()


def install_monitor_layout(plan, *, merge_columns=False):
    """Use a compact chart on output 0, keeping the native widget and sampling."""
    window = ACTIVE_DRAW_WINDOW
    site = ACTIVE_DRAW_SITE
    left, top, right, bottom = MONITOR_BOUNDS
    width, height = right - left, bottom - top
    inner_height = height - 2
    columns = (width - 2) // 2
    guide_step = (width - 2) // 4
    combined_bar_width = (width - 2) // COMBINED_COLUMNS
    setup_run = "" if not merge_columns else f"""
        mov.w r11,#0; str.w r11,[sp,#12];
        movs r5,#2; movs r7,#{columns};
        {constant('r0', 0xA201D65A)} ldrb r0,[r0]; cmp r0,#3; bne columns_ready;
        {constant('r0', 0xA24E1E00)} ldr r0,[r0]; cbnz r0,columns_ready;
        movs r5,#{combined_bar_width}; movs r7,#{COMBINED_COLUMNS};
        columns_ready:
    """
    zero_column = "cbz r0,next_column;" if not merge_columns else "movs r3,#0; cbz r0,bar_height;"
    single_bar = f"""
        movw r1,#{bottom - 1}; subs r1,r1,r3;
        movw r0,#{left + 1}; add.w r0,r0,r6,lsl #1;
        movs r2,#2; mov.w r12,#{FOREGROUND}; bl paint_rect;
    """
    bar = single_bar if not merge_columns else """
        bar_height:
        cmp r11,r3; beq next_column;
        str r3,[sp,#8]; bl flush_bar;
        ldr.w r11,[sp,#8]; str r6,[sp,#12];
    """
    flush = "" if not merge_columns else f"""
        flush_bar:
        cmp r11,#0; beq empty_run;
        ldr r0,[sp,#12]; subs r2,r6,r0; muls r2,r5,r2;
        muls r0,r5,r0; addw r0,r0,#{left + 1};
        movw r1,#{bottom - 1}; sub.w r1,r1,r11;
        mov r3,r11; mov.w r12,#{FOREGROUND}; b paint_rect;
        empty_run: bx lr;
    """
    # DRAW_RECT paints the primary CPU canvas. The stock publisher cleans up
    # to 0x4B0000 bytes. A compact chart only touches the span below.
    first = ((top * MONITOR_WIDTH + left) * 4) & ~63
    end = (((bottom - 1) * MONITOR_WIDTH + right) * 4 + 63) & ~63
    publish = tail(MONITOR_PUBLISH)
    if merge_columns:
        publish = f"""
            cmp r5,#{combined_bar_width}; bne full_publish;
            movs r0,#0; {invoke(0x103FA36A)} cbz r0,full_publish;
            ldrh r1,[r0]; cmp.w r1,#{MONITOR_WIDTH}; bne full_publish;
            ldrh r1,[r0,#2]; cmp.w r1,#{MONITOR_HEIGHT}; bne full_publish;
            {constant('r0', 0xA1821374)} ldr r0,[r0]; cbz r0,full_publish;
            {invoke(0x101E3DDE)} cbz r0,full_publish;
            tst r0,#63; bne full_publish;
            mov r6,r0; {invoke(0x101E3E2A)} cbz r0,published;
            {constant('r0', first)} adds r0,r0,r6;
            {constant('r1', end - first)} {invoke(0x101E9FAC)}
            published: {tail(MONITOR_PAINT_RETURN)}
            full_publish: {tail(MONITOR_PUBLISH)}
        """
    count_setup = "" if merge_columns else f"movs r7,#{columns};"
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

        {setup_run}
        cmp r8,#0; beq frame;
        mov r10,r4; movs r6,#0; {count_setup}
        column:
        adds r0,r6,#1; lsls r0,#8; udiv r0,r0,r7;
        add.w r3,r10,r0,lsl #2;
        movs r0,#0;
        peak:
        ldr r1,[r4],#4; cmp r1,r0; it hi; movhi r0,r1;
        cmp r4,r3; blo peak;
        {zero_column}
        movs r3,#{inner_height}; muls r0,r3,r0; udiv r0,r0,r8;
        cmp r0,#1; it lo; movlo r0,#1;
        cmp r0,r3; it lo; movlo r3,r0;
        {bar}
        next_column:
        adds r6,#1; cmp r6,r7; blo column;
        {'bl flush_bar;' if merge_columns else ''}

        frame:
        movw r0,#{left}; movw r1,#{top}; movs r2,#{width}; movs r3,#1;
        movw r12,#{GUIDES}; bl paint_rect;
        movw r0,#{left}; movw r1,#{bottom - 1}; movs r2,#{width}; movs r3,#1;
        movw r12,#{GUIDES}; bl paint_rect;
        movw r0,#{left}; movw r1,#{top + 1}; movs r2,#1; movs r3,#{inner_height};
        movw r12,#{GUIDES}; bl paint_rect;
        movw r0,#{right - 1}; movw r1,#{top + 1}; movs r2,#1; movs r3,#{inner_height};
        movw r12,#{GUIDES}; bl paint_rect;
        {publish}

        {flush}
        paint_rect:
        strh.w r0,[sp]; strh.w r1,[sp,#2]; strh.w r2,[sp,#4]; strh.w r3,[sp,#6];
        mov r0,sp; mov r1,r12; bx r9;
    """
    target = plan.alloc(assemble(code, plan.address, 768))
    plan.edit(site, jump(site, target, len(window)), "Compact LCD histogram renderer", window)
    plan.edit(MONITOR_RECT, struct.pack("<4h", *MONITOR_BOUNDS), "Compact LCD histogram bounds",
              struct.pack("<4h", *STOCK_MONITOR_BOUNDS))
