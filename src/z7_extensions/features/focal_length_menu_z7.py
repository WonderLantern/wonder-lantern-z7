"""The Z7 d12 lens focal-length preference."""

import struct

from .. import preferences
from ..assembly import constant, invoke
from .grid_z7 import tail


PAGE, CONTROL, TITLE = 0x1C64, 0x7A4C, 0x7A50
CONTROLS = (0x7A4D, 0x7A4E, 0x7A4F)
ROW = 31
BADGE, GROUP_STYLE, DASHES = 0xECD, 0x20, 0xD7
PREFERENCE = 0xA24F2DD5
PAGE_POINTER = 0xA29F8FF0
ALWAYS, DETAILED, OFF = 0, 0xB1, 0xB2
LABELS = {
    TITLE: (0x291, "Lens focal length display", "镜头焦距显示"),
    0x7A52: (0x232, "Always display", "全部取景页面"),
    0x7A53: (0x232, "Detailed view only", "仅详细参数页"),
    0x7A54: (0x233, "Off", "关"),
}


def install_page(plan):
    from .iso_double_click_menu_z7 import _assemble, _events, _words

    im = plan.image
    obj = list(im.words(0xA1836F8C, 11))
    meta = list(im.words(obj[10], 7))
    callbacks = list(im.words(obj[4], 5))
    if (obj[0] != 0x01530002 or meta[5] != 0x20002
            or callbacks != [0x104EFA6B, 0, 0x1040525F, 0, 0]
            or im.words(0x114D3F4C, 8)[:7] != (1, 1, PREFERENCE - 1, 0x114DFF7C,
                                                3, 4, PREFERENCE + 3)
            or im.words(0xA18C2190 + 55 * 12, 3) != (0xA24F24F8, 0x9A0, 0)):
        raise ValueError("Unexpected Z7 d12 menu template or settings padding")

    enter = _assemble(plan, f"""
        push {{r4-r6,lr}}; mov r5,r0;
        {constant('r0', preferences.address(plan, PREFERENCE))} ldrb r0,[r0];
        movw r4,#{CONTROLS[0]};
        cmp r0,#{DETAILED}; bne check_off; movw r4,#{CONTROLS[1]}; b selected;
        check_off: cmp r0,#{OFF}; bne selected; movw r4,#{CONTROLS[2]};
        selected: {invoke(0x10405F00)} cmp r0,#1; beq mark;
        mov r0,r5; mov r1,r4; {invoke(0x10402BC2)}
        mark: mov r0,r5; mov r1,r4; movs r2,#1;
        pop.w {{r4-r6,lr}}; {tail(0x10404CD8)}
    """)
    controls, dispatch, actions = [], [], {}
    templates = im.words(meta[4], 2)
    for index, (mode, marker) in enumerate((("always", ALWAYS), ("detailed", DETAILED), ("off", OFF))):
        stock_row = int(index == 2)
        row = list(im.words(meta[3] + stock_row * 28, 7))
        row[:3] = [0x7A52 + index, 0xFFFF, TITLE]
        row[6] = CONTROLS[index]
        controls.append(_words(*row))
        handler = _assemble(plan, f"""
            {constant('r2', preferences.address(plan, PREFERENCE))} movs r1,#{marker};
            ldrb r3,[r2]; cmp r1,r3; beq unchanged;
            strb r1,[r2]; dmb ish; {tail(preferences.save_target(plan))}
            unchanged: bx lr;
        """)
        actions[mode] = hex(handler)
        dispatch.append(_events(plan, templates[stock_row], 17, {
            0x239: (0x239, handler | 1, 0, 0x3A1),
            0x25F: (0x25F, handler | 1, 0, 0x3A1),
        }))
    bounds = (110, 214, 318)
    rectangles = [plan.alloc(b"".join(struct.pack("<4h", left, y + top, right, y + bottom)
                                      for y in bounds))
                  for left, top, right, bottom in ((72, 0, 702, 48), (150, 4, 690, 44), (690, 0, 696, 48))]
    title = list(im.words(meta[2], 12))
    title[0] = TITLE
    meta[1:6] = [plan.alloc(_words(3, *rectangles)), plan.alloc(_words(*title)),
                 plan.alloc(b"".join(controls)), plan.alloc(_words(*dispatch)), 0x30003]
    callbacks[0] = enter | 1
    obj[0], obj[4], obj[10] = PAGE << 16 | 2, plan.alloc(_words(*callbacks)), plan.alloc(_words(*meta))
    template = plan.alloc(_words(*obj))
    return dict(page=PAGE, parent_page=0x127, row=ROW, control=CONTROL,
                page_pointer=hex(PAGE_POINTER), open=hex(enter), actions=actions,
                control_ids=list(CONTROLS), preference=hex(preferences.address(plan, PREFERENCE)), journal_record=None if hasattr(plan, "card_save") else 55,
                markers=dict(always=ALWAYS, detailed=DETAILED, off=OFF), default="always"), template
