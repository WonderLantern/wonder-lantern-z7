"""The ABI 6 firmware settings category and its stock menu integration."""

from pathlib import Path
import struct

from .. import preferences
from ..assembly import constant, invoke
from .grid_z7 import tail


CATEGORY_PAGE = 0x125
CATEGORY_META = 0xA18719B8
PAGE, GRID_PAGE, NOTICE_PAGE = 0x1C67, 0x1C68, 0x1C69
CONTROL, LABEL, TITLE = 0x7A60, 0x7A61, 0x7A62
GRID_LABEL, GRID_CONTROL = 0x7A63, 0x7A65
FOURTHS_LABEL = 0x7A64
GRID_OFF_LABEL = 0x7A66
NOTICE_CONTROL, NOTICE_LABEL = 0x7A67, 0x7A68
NOTICE_MESSAGE, NOTICE_URL_PREFIX, NOTICE_VERSION, NOTICE_URL_REPO = 0x7A69, 0x7A6A, 0x7A6B, 0x7A6D
NOTICE_APP_VERSION = 0x7A6E
NOTICE_URL = "https://github.com/WonderLantern/Wonder-Lantern-z7"
NOTICE_URL_ROOT, NOTICE_REPOSITORY = NOTICE_URL.rsplit("/", 1)
LAST_ITEM_BADGE = 13
FIRST_BITMAP = 0x1505
MASTER_PAGE, MASTER_LABEL, MASTER_CONTROL = 0x1C92, 0x7AF6, 0x7AF7
# Record 55 padding between properties 0x1185 and 0x1186. ABI 8 stores
# the ISO shortcut in Z7CONFIG.DAT. Its old 0xB75A marker stays disabled.
MASTER_PREF, MASTER_ON = 0xA24F2DD6, 0x574C
GRID_STATUS = 0xFFFF
SETTINGS_TITLE = ("WonderLantern Settings", "WonderLantern设置")
CARD_LABELS = {
    GRID_LABEL: (0x291, "Framing grid style", "取景网格类型"),
    FOURTHS_LABEL: (0x232, "4x4"),
    GRID_OFF_LABEL: (0x233, "Off", "关闭"),
}
RESIDENT_LABELS = {
    LABEL: (0x31C, *SETTINGS_TITLE),
    TITLE: (0x1E6, *SETTINGS_TITLE),
    NOTICE_LABEL: (0x1E6, "Project Notice", "项目声明"),
    NOTICE_MESSAGE: (0x291, "This software is open source. Project URL", "本软件为开源项目，项目地址"),
    NOTICE_URL_PREFIX: (0x291, NOTICE_URL_ROOT + "/"),
    NOTICE_URL_REPO: (0x291, NOTICE_REPOSITORY),
    NOTICE_VERSION: (0x291, "Firmware version: v2.1.1-alpha", "固件版本：v2.1.1-alpha"),
}


def bitmap_ids(rows, master=False):
    return FIRST_BITMAP + 1 + 2 * master, 2 * rows + 3


def _install_badges(plan, first, names, *, resident_for=None, extra=()):
    from .iso_double_click_menu_z7 import _hook, _words

    count = len(names) + len(extra)
    atlas = 0x10D0B7C0
    sentinel = plan.image.words(atlas + FIRST_BITMAP * 20, 5)
    if sentinel != (0, 0, 1, 0x10D25C24, 0):
        raise ValueError("Unexpected native bitmap atlas boundary")
    assets = Path(__file__).with_name("firmware_menu_badges")
    descriptors = []
    for name, width in names:
        png = (assets / f"{name}.png").read_bytes()
        if (png[:8] != b"\x89PNG\r\n\x1a\n"
                or struct.unpack_from(">IIBB", png, 16) != (width, 36, 8, 0)):
            raise ValueError("Unexpected grayscale menu bitmap dimensions")
        descriptors.append(_words(0x100, len(png), 0, 0, plan.alloc(png)))
    table = plan.alloc(b"".join([*descriptors, *extra]))
    fallback = getattr(plan, "resident_fallbacks", {}).get(0x104BD302)
    _hook(plan, 0x104BD302, bytes.fromhex("c5482968826a01eb8101"),
          "Resolve the h menu bitmaps from the card module", f"""
        ldr r1,[r5]; movw r2,#{first}; subs r2,r1,r2;
        cmp r2,#{count}; bhs stock;
        {constant('r0', table)}
        add.w r2,r2,r2,lsl #2; add.w r0,r0,r2,lsl #2;
        ldrh r1,[r0]; strb r1,[r4]; lsrs r1,r1,#8; strb r1,[r4,#1];
        ldr r1,[r0,#4]; str r1,[r4,#4]; ldr r0,[r0,#16]; str r0,[r4,#16];
        pop {{r4-r6,pc}};
        stock: {tail(fallback) if fallback else ''}
        {constant('r0', 0xA180F1AC)} ldr r2,[r0,#0x28]; add.w r1,r1,r1,lsl #2;
        {tail(0x104BD30C)}
    """, resident_for=resident_for)
    return table


def _notice_page(plan, obj, base_meta, title, pointer, *, versioned=False):
    from .iso_double_click_menu_z7 import _words

    labels = (0xFFFF, NOTICE_MESSAGE, NOTICE_URL_PREFIX, NOTICE_URL_REPO, NOTICE_VERSION)
    if versioned:
        labels += (NOTICE_APP_VERSION,)
    # Keep the native selection on an invisible first row. The body uses the
    # normal white text color and omits the selection outline and value cells.
    absent = 0x1143AC08
    if plan.image.words(absent, 2 * len(labels)) != (0xFFFFFFFF,) * (2 * len(labels)):
        raise ValueError("Unexpected native layout for unused fields")
    text = plan.alloc(_words(0xFFFFFFFF, 0xFFFFFFFF) + b"".join(
        struct.pack("<4H", 78, top, 702, top + 40) for top in ((106, 156, 200, 294, 338) if versioned else (106, 156, 200, 294))))
    geometry = plan.alloc(_words(len(labels), absent, text, absent))
    rows = plan.alloc(b"".join(_words(label, 0xFFFF, 0xFFFF, 1, 0x1000, 0, NOTICE_CONTROL + i)
                               for i, label in enumerate(labels)))
    back = plan.alloc(_words(0x231, 0x10404F8B, 0, 1,
                             0x238, 0x10404F87, 0, 0x3A1,
                             0x253, 0x10404F87, 0x10405009, 0x3A1,
                             0x2F2, 0, 0, 0x3A0))
    dispatch = plan.alloc(_words(*([back] * len(labels))))
    meta = base_meta.copy()
    meta[1:6] = [geometry, plan.alloc(_words(NOTICE_LABEL, *title[1:])), rows, dispatch, len(labels) * 0x10001]
    callbacks = plan.alloc(_words(0x104EC719, 0, 0x1040525F, 0, 0))
    page = obj.copy()
    page[0], page[4], page[10] = (NOTICE_PAGE << 16) | 2, callbacks, plan.alloc(_words(*meta))
    return NOTICE_PAGE, pointer, plan.alloc(_words(*page))


def _draw_number(index, resource):
    return f"""
        ldr r0,[r4,#36]; mov r1,{index}; movs r2,#3; {invoke(0x103FCF5C)}
        cbz r0,missing_number; mov r6,r0; mov r1,{resource}; {invoke(0x103FB344)}
        ldr r0,[r4,#12]; {invoke(0x103FB314)}
        cmp r0,#0; mov.w r0,#0x1c; it ne; movne r0,#0x23; str r0,[r6,#0x38];
        missing_number:
    """


def _entry(plan, original, open_page):
    from .iso_double_click_menu_z7 import _events

    return _events(plan, original, 18, {
        0x239: (0x239, open_page | 1, 0, 0x3A0),
        0x252: (0x252, open_page | 1, 0x10405009, 0x3A0),
        0x25F: (0x25F, open_page | 1, 0, 0x3A0),
    })


def _category(plan):
    im = plan.image
    obj = list(im.words(0xA18367A4, 11))
    meta = list(im.words(CATEGORY_META, 7))
    if (obj[0] != 0x1250002 or obj[10] != CATEGORY_META or meta[5] != 0x80008
            or im.words(meta[3] + 7 * 28, 7)[6] != 0x1984):
        raise ValueError("Unexpected native Custom Settings category page")
    return obj, meta


def _notice_row():
    from .iso_double_click_menu_z7 import _words

    return _words(NOTICE_LABEL, 0xFFFF, 0xFFFF, 1, 0x1000, 0xFFFF, NOTICE_CONTROL)


def _settings_page(plan, obj, meta, rows, dispatch, render=0):
    from .iso_double_click_menu_z7 import _words

    title = list(plan.image.words(meta[2], 16))
    title[0] = TITLE
    data = meta.copy()
    data[2:6] = [plan.alloc(_words(*title)), plan.alloc(b"".join(rows)),
                 plan.alloc(_words(*([dispatch] * len(rows)))), 0x80000 | len(rows)]
    callbacks = plan.alloc(_words(0x104EC719, 0, 0x1040525F, 0, render))
    page = obj.copy()
    page[0], page[4], page[10] = (PAGE << 16) | 2, callbacks, plan.alloc(_words(*data))
    return plan.alloc(_words(*page))


def install_category(plan):
    from .iso_double_click_menu_z7 import _assemble, _words
    im = plan.image
    obj, meta = _category(plan)
    original_rows = im.read(meta[3], 8 * 28)
    original_dispatch = im.words(meta[4], 8)
    category_row = _words(LABEL, 0xFFFF, 0xFFFF, 0, 0x1800, FIRST_BITMAP, CONTROL)
    category_rows = plan.alloc(original_rows + category_row)
    open_category = _assemble(plan, f"movs r0,#2; movw r1,#{PAGE}; {tail(0x10404C42)}")
    category_dispatch = plan.alloc(_words(*original_dispatch, _entry(plan, original_dispatch[-1], open_category)))
    plan.edit(CATEGORY_META + 12, _words(category_rows, category_dispatch, 0x80009),
              "Add the firmware settings category", _words(*meta[3:6]))
    category_render = _assemble(plan, f"""
        push {{r4-r8,lr}}; mov r4,r0; {invoke(0x104EC724)} mov r7,r0;
        mov r0,r4; movw r1,#{CONTROL}; {invoke(0x10402B96)}
        cmp r0,#0; blt done; mov r5,r0; movw r8,#{FIRST_BITMAP};
        {_draw_number('r5', 'r8')}
        done: mov r0,r7; pop {{r4-r8,pc}};
    """)
    plan.edit(obj[4] + 16, _words(category_render | 1), "Draw the h category badge",
              _words(0x104EC725))
    return obj, meta, original_dispatch


def _master_row():
    from .iso_double_click_menu_z7 import _words
    return _words(MASTER_LABEL, 0xFFFF, MASTER_LABEL, 1, 0x1805, 0, MASTER_CONTROL)


def _master_render(plan):
    from .iso_double_click_menu_z7 import _assemble
    return _assemble(plan, f"""
        push {{r4-r8,lr}}; mov r4,r0; movw r1,#{MASTER_CONTROL}; {invoke(0x10402B96)}
        cmp r0,#0; blt done; mov r5,r0;
        {constant('r0', MASTER_PREF)} ldrh r0,[r0]; movw r1,#{MASTER_ON};
        movw r7,#{FIRST_BITMAP+1}; movs r6,#0xd1; cmp r0,r1; bne draw;
        adds r7,#1; adds r6,#1;
        draw: mov r8,r6;
        {_draw_number('r5', 'r7')}
        ldr r0,[r4,#36]; mov r1,r5; movs r2,#0; {invoke(0x103FCF5C)}
        cbz r0,done; mov r1,r8; {invoke(0x103FB344)}
        done: movs r0,#0; pop {{r4-r8,pc}};
    """)


def install_resident(card):
    from ..card_plan import RESIDENT_MENU_OFFSET, RESIDENT_NOTICE_OFFSET, WORKSPACE
    from .iso_double_click_menu_z7 import _assemble, _install_page_resolver, _words, install_labels

    plan = card.resident
    labels = dict(RESIDENT_LABELS)
    if card.af_module:
        labels.update(notice_versions())
        labels[MASTER_LABEL] = (0x291, "Enable WonderLantern extensions", "启用WonderLantern扩展功能")
    names = [("h", 36)]
    if card.af_module:
        names.extend([("h0", 36), ("h0-star", 36)])
    install_labels(plan, labels, (FIRST_BITMAP, len(names)), resident_for=card)
    _install_badges(plan, FIRST_BITMAP, names, resident_for=card)
    obj, meta, original_dispatch = install_category(plan)
    rows = [_notice_row()]
    extra_pages = []
    render = 0
    if card.af_module:
        from .iso_double_click_menu_z7 import _install_page
        pointer = WORKSPACE + 56
        plan.master_activate = plan.alloc(bytes(8))
        apply = _assemble(plan, f"""
            push {{r4,lr}}; mov r4,r0;
            {constant('r2', MASTER_PREF)} ldrh r1,[r2]; cmp r1,r0; beq saved;
            strh r0,[r2]; dmb ish; {invoke(preferences.save_target(plan))}
            saved: cbz r4,done;
            {constant('r2', WORKSPACE)} movs r1,#0; str r1,[r2];
            {invoke(plan.master_activate)}
            done: pop {{r4,pc}};
        """)
        info, template = _install_page(
            plan, page=MASTER_PAGE, label_id=MASTER_LABEL, controls_ids=(0x7AF8, 0x7AF9),
            preference=MASTER_PREF, on_marker=MASTER_ON, pointer=pointer,
            clear_gesture=False, defer_getter=True, apply=apply)
        extra_pages.append((MASTER_PAGE, pointer, template))
        rows.append(_master_row())
        card.master_render = _master_render(plan)
        render = card.master_render | 1
        info.update(control=MASTER_CONTROL, row=1, preference=hex(MASTER_PREF), on_marker=hex(MASTER_ON),
                    render=hex(card.master_render), journal_record=55)
        card.features["master_switch"] = info
        select = _assemble(plan, f"""
            push {{r4,lr}}; {invoke(0x104061EC)} cbz r0,done;
            ldrh r1,[r0,#22]; ldrh r0,[r0,#24]; adds r0,r1;
            movw r1,#{NOTICE_PAGE}; cbz r0,open; movw r1,#{MASTER_PAGE};
            open: movs r0,#2; pop.w {{r4,lr}}; {tail(0x10404C42)}
            done: pop {{r4,pc}};
        """)
        dispatch = _entry(plan, original_dispatch[-1], select)
    else:
        open_notice = _assemble(plan, f"movs r0,#2; movw r1,#{NOTICE_PAGE}; {tail(0x10404C42)}")
        dispatch = _entry(plan, original_dispatch[-1], open_notice)
    settings = _settings_page(plan, obj, meta, rows, dispatch, render)
    title = list(plan.image.words(meta[2], 16))
    notice = _notice_page(plan, obj, meta, title, WORKSPACE + RESIDENT_NOTICE_OFFSET, versioned=card.af_module)
    _install_page_resolver(plan, [(PAGE, WORKSPACE + RESIDENT_MENU_OFFSET, settings), notice, *extra_pages], resident_for=card)


def notice_versions(version=None):
    from ..card_relocation import AF_ABI

    app = (f"Z7APP.BIN version: {version}", f"Z7APP.BIN版本：{version}") if version else (
        "Z7APP.BIN is not loaded", "未加载Z7APP.BIN")
    return {
        NOTICE_VERSION: (0x291, f"Loader version: ABI {AF_ABI}", f"加载器版本：ABI {AF_ABI}"),
        NOTICE_APP_VERSION: (0x291, *app),
    }


def install(plan, settings):
    from .iso_double_click_menu_z7 import _assemble, _words

    obj, meta = _category(plan)
    if len(settings) > LAST_ITEM_BADGE:
        raise ValueError("Firmware settings exceed the available numbered badges")
    first_bitmap, bitmap_count = bitmap_ids(len(settings), plan.af_module)
    badges = list(range(1, len(settings) + 1))
    if getattr(plan, "burst_hpp", False):
        badges[-1] = 13
    names = [*((f"h{i}", 36) for i in badges),
             *((f"h{i}-star", 36) for i in badges),
             *((f"h-grid-{i}", 72) for i in (4, 3, 2))]
    extra = getattr(plan, "photo_af_icons", ())
    bitmap_table = (_install_badges(plan, first_bitmap, names, extra=extra)
                    if extra else _install_badges(plan, first_bitmap, names))
    original_dispatch = plan.image.words(meta[4], 8)

    page_ids = (NOTICE_PAGE, *((MASTER_PAGE,) if plan.af_module else ()), *(setting[0] for setting in settings))
    pages = plan.alloc(struct.pack(f"<{len(page_ids)}H", *page_ids))
    open_setting = _assemble(plan, f"""
        push {{r4,lr}}; {invoke(0x104061EC)} cbz r0,done;
        ldrh r1,[r0,#2]; movw r2,#{PAGE}; cmp r1,r2; bne done;
        ldrh r1,[r0,#22]; ldrh r0,[r0,#24]; adds r1,r1,r0;
        cmp r1,#{len(page_ids)}; bhs done;
        {constant('r2', pages)} ldrh.w r1,[r2,r1,lsl #1]; movs r0,#2;
        pop.w {{r4,lr}}; {tail(0x10404C42)}
        done: pop {{r4,pc}};
    """)
    row_dispatch = _entry(plan, original_dispatch[-1], open_setting)
    rows = [_notice_row()]
    if plan.af_module:
        rows.append(_master_row())
    positions = {}
    render_data = []
    for index, (_, label, control, pref, default, on, off) in enumerate(settings):
        flags = 0x1801 if on in (None, GRID_STATUS) else 0x1805
        rows.append(_words(label, 0xFFFF, label, 1, flags, 0, control))
        positions[control] = len(rows) - 1
        render_data.append(struct.pack("<I2H2BH", preferences.address(plan, pref), control,
                                       first_bitmap + index, default, off, on or 0))
    values = plan.alloc(b"".join(render_data))
    first_grid_bitmap = first_bitmap + 2 * len(settings)
    render = _assemble(plan, f"""
        push.w {{r4-r8,sb,sl,lr}}; mov r4,r0;
        {invoke(plan.master_render) if plan.af_module else ""}
        {constant('sb', values)}
        add.w sl,sb,#{12 * len(settings)};
        row:
        ldrh r1,[sb,#4]; mov r0,r4; {invoke(0x10402B96)}
        cmp r0,#0; blt next; mov r5,r0;
        ldr r0,[sb]; ldrh r8,[r0]; ldrh r7,[sb,#6]; ldrb r1,[sb,#8];
        cmp r8,r1; it ne; addne r7,#{len(settings)};
        {_draw_number('r5', 'r7')}
        ldr r0,[r4,#36]; mov r1,r5; movs r2,#0; {invoke(0x103FCF5C)}
        cbz r0,next;
        ldrh r2,[sb,#10]; movw r1,#{GRID_STATUS}; cmp r2,r1; beq grid;
        cbz r2,multiple;
        cmp r8,r2; mov.w r1,#0xd1; it eq; moveq r1,#0xd2; b status;
        multiple: ldrb r2,[sb,#9]; cmp r8,r2;
        mov.w r1,#0xd7; it eq; moveq r1,#0xd1; b status;
        grid: movs r1,#0xd1; cmp r8,#0; beq status;
        subs.w r1,r8,#1; cmp r1,#3; it eq; moveq r1,#2;
        movw r2,#{first_grid_bitmap}; add r1,r2;
        status: {invoke(0x103FB344)}
        next: add.w sb,sb,#12; cmp sb,sl; blo row;
        movs r0,#0; pop.w {{r4-r8,sb,sl,pc}};
    """)
    template = _settings_page(plan, obj, meta, rows, row_dispatch, render | 1)
    plan.features["firmware_menu"] = dict(page=PAGE, category_page=CATEGORY_PAGE, category_row=8,
                                         control=CONTROL, title=TITLE, label=LABEL, render=hex(render),
                                         template=hex(template), rows=positions,
                                         notice_page=NOTICE_PAGE, notice_control=NOTICE_CONTROL, notice_url=NOTICE_URL,
                                         category_storage="EG161080.BIN", notice_storage="EG161080.BIN",
                                         category_bitmap=FIRST_BITMAP,
                                         bitmap_first=first_bitmap, bitmap_count=bitmap_count,
                                         grid_bitmap_first=first_grid_bitmap,
                                         bitmap_table=hex(bitmap_table))
    grid = plan.features["grid"]
    grid.update(parent_page=PAGE, row=positions[GRID_CONTROL], control=GRID_CONTROL, default="4x4")
    pages = [(PAGE, plan.alloc(bytes(4)), template),
             (GRID_PAGE, plan.alloc(bytes(4)), int(grid["object"], 16))]
    if extra:
        plan.features["firmware_menu"].update(bitmap_count=bitmap_count + len(extra))
    return pages
