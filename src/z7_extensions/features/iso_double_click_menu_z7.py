"""Add the ISO shortcut switch to the Z7 C 3.80 Custom Settings menu."""

import struct
from functools import partial

from .. import preferences
from ..assembly import assemble, constant, invoke, jump
from . import af_on_af_c_z7 as af
from .grid_z7 import tail
from .iso_double_click_z7 import ON_MARKER, PREFERENCE, STATE


PARENT_PAGE = 0x127
PAGE = 0x1C62
ROW = 45
CONTROL = 0x7A44
ON_CONTROL, OFF_CONTROL = 0x7A45, 0x7A46
LABEL = 0x7A47
F8_BADGE = 0x76E
CONTROLS_BADGE_STYLE = 0x22
PAGE_POINTER = STATE + 16
AF_PAGE, AF_CONTROL, AF_LABEL, AF_BADGE = 0x1C63, 0x7A48, 0x7A4B, 0x76F
AF_CONTROLS = (0x7A49, 0x7A4A)
AF_CENTER_CONTROL = 0x7A5D
AF_MODE_LABEL, AF_CENTER_LABEL = 0x7A5E, 0x7A5F


def _words(*words):
    return struct.pack(f"<{len(words)}I", *words)


def _assemble(plan, source, capacity=768):
    return plan.alloc(assemble(source, plan.address, capacity))


def _hook(plan, site, expected, name, source, *, capacity=768, resident_for=None):
    code = _assemble(plan, source, capacity)
    if resident_for is None:
        plan.edit(site, jump(site, code, len(expected)), name, expected)
    else:
        resident_for.resident_fallbacks[site] = code
    return code


def _events(plan, original, count, replacements):
    events = [plan.image.words(original + i * 16, 4) for i in range(count)]
    if events[-1] != (0x2F2, 0, 0, 0x3A0):
        raise ValueError("Unexpected native menu dispatch terminator")
    if not replacements.keys() <= {event[0] for event in events}:
        raise ValueError("Missing native menu dispatch event")
    return plan.alloc(b"".join(_words(*replacements.get(event[0], event)) for event in events))


def install_labels(plan, labels, bitmap_ids=None, *, resident_for=None):
    hook = partial(_hook, plan, resident_for=resident_for)
    fallbacks = getattr(plan, "resident_fallbacks", {})
    style_fallback = fallbacks.get(0x104BD22C)
    preserve_fallback = fallbacks.get(0x104BD2B6)
    text_fallback = fallbacks.get(0x104BD4FC)
    # Keep the custom resource ID for text and use a stock ID for font style.
    style_ids, style_values, preserve_ids, data = [], [], [], []
    for resource, (style, english, *translation) in (labels.items() if bitmap_ids is None else ()):
        style_ids.append(f"movw r3,#{resource}; cmp r2,r3; beq style_{resource};")
        style_values.append(f"style_{resource}: movw r2,#{style}; b apply_style;")
        preserve_ids.append(f"movw r3,#{resource}; cmp r2,r3; beq custom_label;")
        selector = f"movw r12,#{resource}; cmp r1,r12; bne next_{resource};"

        def payload(text):
            encoded = text.encode("utf-16-le")
            address = plan.alloc(encoded + b"\0\0")
            return f"{constant('r12', address)} str.w r12,[r2]; mov.w r12,#{len(encoded)}; b length;"

        if translation:
            selector += f"cmp r0,#8; beq simplified_{resource};"
        data.append(selector + payload(english))
        if translation:
            data.append(f"simplified_{resource}: " + payload(translation[0]))
        data.append(f"next_{resource}:")

    bitmap_check = ""
    style_select = f"{' '.join(style_ids)} b original; {''.join(style_values)}"
    preserve_select = f"{' '.join(preserve_ids)} b original;"
    text_select = ' '.join(data)
    if bitmap_ids:
        first, count = bitmap_ids
        bitmap_check = f"""
            cmp r1,#0; bne text_style;
            ldr r2,[r0]; movw r3,#{first}; subs r2,r2,r3;
            cmp r2,#{count}; bhs original; bx lr;
            text_style:
        """
        lookup = _install_label_table(plan, labels)
        find = f"push {{r3,lr}}; {invoke(lookup)} pop.w {{r3,lr}}; cmp.w r12,#0;"
        style_select = f"{find} beq original; ldrh r2,[r12,#2];"
        preserve_select = f"{find} bne custom_label; b original;"
        text_select = f"""
            push {{r2,lr}}; mov r2,r1; {invoke(lookup)} pop.w {{r2,lr}};
            cmp.w r12,#0; beq original;
            cmp r0,#8; bne english;
            ldr.w r12,[r12,#8]; b copy;
            english: ldr.w r12,[r12,#4];
            copy:
            push {{r0,lr}}; adds.w r0,r12,#4; str r0,[r2];
            ldr.w r0,[r12]; str r0,[r3]; pop {{r0,pc}};
            original:
        """
    hook(0x104BD22C, bytes.fromhex("fa4b4ff0000239b1"),
          "Style custom labels with native menu fonts", f"""
        {bitmap_check} cmp r1,#1; bne original;
        ldr r2,[r0]; {style_select}
        apply_style: str r2,[r0];
        original:
        {tail(style_fallback) if style_fallback else ''}
        {constant('r3', 0xA180F1AC)} mov.w r2,#0; cbnz r1,check;
        {tail(0x104BD244)}
        check: {tail(0x104BD234)}
    """)
    hook(0x104BD2B6, bytes.fromhex("38b50546d7480121c468"),
          "Keep custom resources for native text lookup", f"""
        ldr r2,[r0]; {preserve_select}
        custom_label:
        {constant('r0', 0xA180F1AC)} ldr r0,[r0,#12]; bx lr;
        original:
        {tail(preserve_fallback) if preserve_fallback else ''}
        push {{r3,r4,r5,lr}}; mov r5,r0;
        {constant('r0', 0xA180F1AC)} movs r1,#1; ldr r4,[r0,#12];
        {tail(0x104BD2C0)}
    """)
    return hook(0x104BD4FC, bytes.fromhex("2de9ff4101211d46"),
                 "Supply custom UTF-16 menu labels", f"""
        {text_select}
        {tail(text_fallback) if text_fallback else ''}
        push.w {{r0-r8,lr}}; movs r1,#1; mov r5,r3;
        {tail(0x104BD4FC + 8)}
        length: str.w r12,[r3]; bx lr;
    """, capacity=1024)


def _install_label_table(plan, labels):
    strings, entries = {}, []
    for resource, (style, english, *translation) in labels.items():
        pointers = []
        for text in (english, translation[0] if translation else english):
            if text not in strings:
                encoded = text.encode("utf-16-le")
                strings[text] = plan.alloc(_words(len(encoded)) + encoded + b"\0\0")
            pointers.append(strings[text])
        entries.append(struct.pack("<2H2I", resource, style, *pointers))
    table = plan.alloc(b"".join(entries))
    return _assemble(plan, f"""
        push {{r0,r1}}; {constant('r12', table)} movs r0,#{len(entries)};
        row: ldrh r1,[r12]; cmp r1,r2; beq found;
        add.w r12,r12,#12; subs r0,#1; bne row;
        mov.w r12,#0;
        found: pop {{r0,r1}}; bx lr;
    """)


def _three_row_geometry(plan):
    if getattr(plan, "firmware_menu", False) and hasattr(plan, "three_row_geometry"):
        return plan.three_row_geometry
    rectangles = [
        plan.alloc(b"".join(struct.pack("<4h", left, y + top, right, y + bottom)
                            for y in (110, 214, 318)))
        for left, top, right, bottom in ((72, 0, 702, 48), (150, 4, 690, 44), (690, 0, 696, 48))
    ]
    address = plan.alloc(_words(3, *rectangles))
    if getattr(plan, "firmware_menu", False):
        plan.three_row_geometry = address
    return address


def _install_page(plan, *, page=PAGE, label_id=LABEL, controls_ids=(ON_CONTROL, OFF_CONTROL),
                  preference=PREFERENCE, on_marker=ON_MARKER, pointer=PAGE_POINTER,
                  clear_gesture=True, defer_getter=False, alternate=None, choices=None, apply=None, icons=None, refresh=None):
    im = plan.image
    obj = list(im.words(0xA1836F8C, 11))
    meta = list(im.words(obj[10], 7))
    callbacks = list(im.words(obj[4], 5))
    if (obj[0] != 0x01530002 or meta[5] != 0x20002
            or callbacks != [0x104EFA6B, 0, 0x1040525F, 0, 0]):
        raise ValueError("Unexpected original On/Off page")

    preference = preferences.address(plan, preference)
    if choices is None:
        choices = ((0x232, "on", on_marker), (0x233, "off", 0))
    selected_control = f"movw r4,#{controls_ids[-1]};"
    for index, (control, (_, _, marker)) in enumerate(zip(controls_ids[:-1], choices[:-1])):
        selected_control += f"""
            movw r1,#{marker}; cmp r0,r1; bne next_choice_{index};
            movw r4,#{control}; b selected;
            next_choice_{index}:
        """
    enter = _assemble(plan, f"""
        push {{r4-r6,lr}}; mov r5,r0;
        {invoke(refresh) if refresh else ''}
        {constant('r0', preference)} ldrh r0,[r0];
        {selected_control}
        selected:
        {invoke(0x10405F00)} cmp r0,#1; beq mark;
        mov r0,r5; mov r1,r4; {invoke(0x10402BC2)}
        mark: mov r0,r5; mov r1,r4; movs r2,#1;
        pop.w {{r4-r6,lr}}; {tail(0x10404CD8)}
    """)
    controls, dispatch, handlers = [], [], {}
    templates = im.words(meta[4], 2)
    for control, (label, name, marker) in zip(controls_ids, choices):
        stock_row = int(name == "off")
        row = list(im.words(meta[3] + 28 * stock_row, 7))
        if row[0] != 0x232 + stock_row or row[6] != 0x1901 + stock_row:
            raise ValueError("Unexpected native On/Off row")
        row[:3] = [label, 0xFFFF, label_id]
        if icons:
            row[4:6] = [0x1001, icons[len(controls)]]
        row[6] = control
        controls.append(_words(*row))
        handler_code = f"""
            {constant('r2', STATE) + ' movs r1,#0; str r1,[r2];' if clear_gesture else ''}
            {constant('r2', preference)} movw r1,#{marker};
            ldrh r3,[r2]; cmp r1,r3; beq unchanged;
            strh r1,[r2]; dmb ish; {tail(preferences.save_target(plan))}
            unchanged: bx lr;
        """
        if apply:
            handler_code = f"movw r0,#{marker}; {tail(apply)}"
        if icons:
            if dispatch:
                dispatch.append(dispatch[0])
                handlers[name] = handlers[choices[0][1]]
                continue
            handler_code = f"""
                push {{r4,lr}}; {invoke(0x104061EC)}
                ldrh r1,[r0,#22]; ldrh r0,[r0,#24]; adds r0,r1;
                pop.w {{r4,lr}}; {tail(apply)}
            """
        handler = _assemble(plan, handler_code)
        handlers[name] = hex(handler)
        dispatch.append(_events(plan, templates[stock_row], 17, {
            0x239: (0x239, handler | 1, 0, 0x3A1),
            0x25F: (0x25F, handler | 1, 0, 0x3A1),
        }))

    title = list(im.words(meta[2], 12))
    if title[0] != 0x6F9:
        raise ValueError("Unexpected original On/Off title")
    title[0] = label_id
    meta[2] = plan.alloc(_words(*title))
    meta[3] = plan.alloc(b"".join(controls))
    meta[4] = plan.alloc(_words(*dispatch))
    if icons:
        if len(icons) != len(choices) or len(choices) != 6:
            raise ValueError("Expected six native icon rows")
        meta[0], meta[1], meta[5], meta[6] = 0x1000, 0x114418A8, 0x60006, 0x1000
    if len(choices) == 3:
        meta[1] = _three_row_geometry(plan)
        meta[5] = 0x30003
    callbacks[0] = enter | 1
    obj[0] = page << 16 | 2
    obj[4] = plan.alloc(_words(*callbacks))
    obj[10] = plan.alloc(_words(*meta))
    template = plan.alloc(_words(*obj))

    info = dict(page=page, page_pointer=hex(pointer), open=hex(enter),
                actions=handlers, control_ids=list(controls_ids))
    if defer_getter:
        return info, template

    # Resolve the custom page separately so the original type-2 page
    # array and its indexes stay in place. The native transition already
    # handles a null result if the UI allocation fails.
    choose_template = constant("r1", template)
    page_check = f"movw r12,#{page}; cmp r1,r12; bne original; {constant('r2', pointer)}"
    if alternate:
        page_check = f"""
        movw r12,#{page}; cmp r1,r12; beq primary;
        movw r12,#{AF_PAGE}; cmp r1,r12; bne original;
        {constant('r2', af.PAGE_POINTER)} b lookup;
        primary: {constant('r2', pointer)}
        lookup:
        """
        choose_template = f"""
        {constant('r1', af.PAGE_POINTER)} cmp r4,r1; bne iso_template;
        {constant('r1', alternate)} b copy;
        iso_template: {constant('r1', template)}
        copy:
        """
    getter = _hook(plan, 0x103FCCC2, bytes.fromhex("072802464ff0000008d24e48"),
                   "Resolve the shortcut settings page", f"""
        cmp r0,#2; bne original;
        {page_check} ldr r0,[r2]; cmp r0,#0; bne done;
        push {{r4,lr}}; mov r4,r2;
        movs r0,#44; movs r1,#0; {invoke(0x1016FE38)}
        cmp r0,#0; beq return_page;
        {choose_template} movs r2,#44;
        loop: subs r2,#4; ldr r3,[r1,r2]; str r3,[r0,r2]; bne loop;
        dmb ish; str r0,[r4];
        return_page: pop {{r4,pc}};
        done: bx lr;
        original: cmp r0,#7; mov r2,r0; mov.w r0,#0; bhs invalid;
        {constant('r0', 0xA200DA5C)} {tail(0x103FCCCE)}
        invalid: bx lr;
    """)
    return info | dict(page_getter=hex(getter))


def _install_list_rendering(plan, callbacks, *, iso, af_on, focal, joystick, wide_area):
    from . import focal_length_menu_z7 as d12, menu_joystick_z7 as joy, wide_area_af_z7 as wide
    af_status_marker = None if hasattr(plan, "card_preferences") else af.ON_MARKER

    # The native list renderer leaves custom number widgets on resource 0.
    # Give each added row its original number bitmap and category palette.
    def number(control, resource, style, skip, missing):
        draw = (f"mov r7,r0; movw r1,#{resource}; {invoke(0x103FB344)} "
                f"movs r0,#{style}; str r0,[r7,#0x38];" if resource else
                f"movs r1,#0; {invoke(0x103FB30A)}")
        return f"""
        mov r0,r4; movw r1,#{control}; {invoke(0x10402B96)}
        cmp r0,#0; blt {skip}; mov r5,r0;
        ldr r0,[r4,#36]; mov r1,r5; movs r2,#3; {invoke(0x103FCF5C)}
        cbz r0,{missing}; {draw}
        """

    def row(control, badge, preference, marker, skip, show_value, style=CONTROLS_BADGE_STYLE):
        status = ("cmp r1,#0; mov.w r1,#0xd1; it ne; movne r1,#0xd7;" if marker is None else
                  f"movw r2,#{marker}; cmp r1,r2; mov.w r1,#0xd1; it eq; moveq r1,#0xd2;")
        return f"""
        {number(control, badge, style, skip, show_value)}
        {show_value}:
        ldr r0,[r4,#36]; mov r1,r5; movs r2,#0; {invoke(0x103FCF5C)}
        {constant('r1', preference)} ldrh r1,[r1]; {status}
        {invoke(0x103FB344)}
        """

    after_joystick = 'focal_row' if focal else 'done'
    after_shortcuts = 'joystick_row' if joystick else after_joystick
    render = _assemble(plan, f"""
        push {{r4-r8,lr}}; mov r4,r0; {invoke(0x104ECF14)} mov r6,r0;
        {row(wide.CONTROL, wide.BADGE, preferences.address(plan, wide.PREFERENCE), wide.ON_MARKER, 'iso_row', 'wide_value', wide.GROUP_STYLE) if wide_area else ''}
        iso_row:
        {row(CONTROL, F8_BADGE, preferences.address(plan, PREFERENCE), ON_MARKER, 'next_row' if af_on else after_shortcuts, 'iso_value') if iso else ''}
        next_row:
        {row(AF_CONTROL, AF_BADGE, preferences.address(plan, af.PREFERENCE), af_status_marker, after_shortcuts, 'af_value') if af_on else ''}
        joystick_row:
        {row(joy.CONTROL, joy.BADGE, preferences.address(plan, joy.PREFERENCE), joy.ON_MARKER, after_joystick, 'joystick_value') if joystick else ''}
        focal_row:
        {number(d12.CONTROL, d12.BADGE, d12.GROUP_STYLE, 'done', 'done') if focal else ''}
        done: mov r0,r6; pop {{r4-r8,pc}};
    """)
    plan.edit(callbacks + 16, _words(render | 1), "Draw the f8 label and saved On/Off value",
              _words(0x104ECF15))


def _install_page_resolver(plan, pages, *, resident_for=None):
    cases = []
    for page, pointer, template in pages:
        cases.append(f"""
            movw r12,#{page}; cmp r1,r12; bne next_{page};
            {constant('r2', pointer)} {constant('r3', template)} b lookup;
            next_{page}:
        """)
    fallback = getattr(plan, "resident_fallbacks", {}).get(0x103FCCC2)
    page_check = getattr(plan, "photo_af_entries", {}).get("z7_card_f2_page_check")
    check = (f"push.w {{r0-r3,r12,lr}}; {invoke(page_check)} pop.w {{r0-r3,r12,lr}};"
             if page_check else "")
    return _hook(plan, 0x103FCCC2, bytes.fromhex("072802464ff0000008d24e48"),
                 "Resolve the extended settings pages", f"""
        {check}
        cmp r0,#2; bne original;
        {' '.join(cases)} b original;
        lookup: ldr r0,[r2]; cmp r0,#0; bne done;
        push {{r4-r6,lr}}; mov r4,r2; mov r5,r3;
        movs r0,#44; movs r1,#0; {invoke(0x1016FE38)}
        cmp r0,#0; beq return_page;
        movs r2,#44;
        loop: subs r2,#4; ldr r3,[r5,r2]; str r3,[r0,r2]; bne loop;
        dmb ish; str r0,[r4];
        return_page: pop {{r4-r6,pc}};
        done: bx lr;
        original: {tail(fallback) if fallback else ''}
        cmp r0,#7; mov r2,r0; mov.w r0,#0; bhs invalid;
        {constant('r0', 0xA200DA5C)} {tail(0x103FCCCE)}
        invalid: bx lr;
    """, resident_for=resident_for)


def _install_legacy_list(plan, *, iso, af_on, focal, joystick, wide_area):
    from . import focal_length_menu_z7 as d12, menu_joystick_z7 as joy, wide_area_af_z7 as wide

    im = plan.image
    meta_address = 0xA18719E8
    meta = list(im.words(meta_address, 7))
    obj = im.words(0xA18367FC, 11)
    if obj[10] != meta_address or meta[5] != 0x00080033:
        raise ValueError("Unexpected Custom Settings list")
    count = meta[5] & 0xFFFF
    rows = [im.words(meta[3] + index * 28, 7) for index in range(count)]
    dispatch = list(im.words(meta[4], count))
    if rows[ROW - 1][6] != 0x1979 or rows[ROW][6] != 0x1A69:
        raise ValueError("Unexpected f7 or g1 control")
    # The generic event dispatcher constrains type-2 page IDs below 0x3A0.
    # Open this separately resolved page through the native transition API.
    settings = [(ROW, PAGE, LABEL, CONTROL, 0x1805)] if iso else []
    if af_on:
        settings.append((ROW + 1, AF_PAGE, AF_LABEL, AF_CONTROL, 0x1805))
    if joystick:
        settings.append((ROW + len(settings), joy.PAGE, joy.TITLE, joy.CONTROL, 0x1805))
    stock_events = dispatch[ROW - 1]
    if focal:
        if rows[d12.ROW - 1][6] != 0x19CD or rows[d12.ROW][6] != 0x1904:
            raise ValueError("Unexpected d11 or e1 control")
        settings = [(d12.ROW, d12.PAGE, d12.TITLE, d12.CONTROL, 0x1801)] + [
            (index + 1, page, label, control, flags)
            for index, page, label, control, flags in settings
        ]
    if wide_area:
        if (rows[wide.ROW - 1][6], rows[wide.ROW][6]) != (0x19C1, 0x18B7):
            raise ValueError("Unexpected a13 or b1 control")
        settings = [(wide.ROW, wide.PAGE, wide.TITLE, wide.CONTROL, 0x1805)] + [
            (index + 1, page, label, control, flags)
            for index, page, label, control, flags in settings
        ]
    for index, page, label_id, control, flags in settings:
        value = d12.DASHES if control == d12.CONTROL else 0
        rows.insert(index, (label_id, 0xFFFF, label_id, 1, flags, value, control))
        open_page = _assemble(plan, f"""
            movs r0,#2; movw r1,#{page}; {tail(0x10404C42)}
        """)
        dispatch.insert(index, _events(plan, stock_events, 32, {
            0x239: (0x239, open_page | 1, 0, 0x3A0),
            0x252: (0x252, open_page | 1, 0x10405009, 0x3A0),
            0x25F: (0x25F, open_page | 1, 0, 0x3A0),
        }))
    rows_addr = plan.alloc(b"".join(_words(*row) for row in rows))
    events_addr = plan.alloc(_words(*dispatch))
    plan.edit(meta_address + 12, _words(rows_addr, events_addr, meta[5] + len(settings)),
              "Insert extension rows in Custom Settings", _words(meta[3], meta[4], meta[5]))

    # Group 6 in the lookup table is the f Controls category.
    group_table = 0x10658F00
    original = im.read(group_table, 52 * 16)
    if iso:
        original += _words(CONTROL << 16 | 0xFFFF, 6, F8_BADGE, CONTROLS_BADGE_STYLE)
    if af_on:
        original += _words(AF_CONTROL << 16 | AF_CONTROL, 6, AF_BADGE, CONTROLS_BADGE_STYLE)
    if joystick:
        original += _words(joy.CONTROL << 16 | joy.CONTROL, 6, joy.BADGE, CONTROLS_BADGE_STYLE)
    if focal:
        original += _words(d12.CONTROL << 16 | 0xFFFF, 4, d12.BADGE, d12.GROUP_STYLE)
    if wide_area:
        original += _words(wide.CONTROL << 16 | 0xFFFF, wide.GROUP, wide.BADGE, wide.GROUP_STYLE)
    groups = plan.alloc(original)
    for site in (0x104ECB0C, 0x104F7954):
        plan.edit(site, _words(groups), "Classify f8 with f Controls", _words(group_table))
    group_count = 52 + len(settings)
    plan.edit(0x104EC8C4, bytes((group_count, 0x21)), "Include shortcuts in Custom Settings group lookup",
              bytes.fromhex("3421"))
    plan.edit(0x104F7578, bytes((group_count, 0x29)), "Classify shortcuts in the secondary group lookup",
              bytes.fromhex("3429"))
    plan.edit(0x104F7614, bytes((group_count, 0x29)), "Resolve native shortcut numbers in the group table",
              bytes.fromhex("3429"))
    if iso or af_on or focal or joystick or wide_area:
        _install_list_rendering(plan, obj[4], iso=iso, af_on=af_on, focal=focal,
                                joystick=joystick, wide_area=wide_area)


def install_menu(plan, *, iso=True, af_on=False, focal=False, joystick=False, additional_labels=None):
    from . import firmware_menu_z7 as firmware
    from . import focal_length_menu_z7 as d12, menu_joystick_z7 as joy, wide_area_af_z7 as wide

    wide_area = wide.PREFERENCE in getattr(plan, "card_preferences", {})
    firmware_menu = getattr(plan, "firmware_menu", False)
    if not firmware_menu:
        _install_legacy_list(plan, iso=iso, af_on=af_on, focal=focal,
                             joystick=joystick, wide_area=wide_area)
    labels = {LABEL: (0x291, "ISO button double-click", "连按ISO按钮切换ISO AUTO")} if iso else {}
    if af_on:
        labels[AF_LABEL] = (0x291, "Use AF-C with AF-ON", "AF-ON对焦使用AF-C")
        if hasattr(plan, "card_preferences"):
            labels[AF_LABEL] = (0x291, "Custom AF-ON function", "自定义AF-ON功能")
            labels[AF_MODE_LABEL] = (0x232, "Switch AF-S to AF-C", "AF-S切换为AF-C")
            labels[AF_CENTER_LABEL] = (0x232, "Switch to center-point AF", "切换为中央单点对焦")
    if joystick and not getattr(plan, "af_module", False):
        labels[joy.TITLE] = joy.LABEL
    labels.update(additional_labels or {})
    if focal:
        labels.update(d12.LABELS)
    if wide_area:
        labels[wide.TITLE] = wide.LABEL
    if firmware_menu:
        firmware.install_resident(plan)
        if plan.af_module:
            labels.update(firmware.notice_versions(plan.release_version))
        labels.update(firmware.CARD_LABELS)
        from . import grid_native_z7
        settings = [(firmware.GRID_PAGE, firmware.GRID_LABEL, firmware.GRID_CONTROL,
                     grid_native_z7.RAW, 1, firmware.GRID_STATUS, 0)]
        if focal:
            settings.append((d12.PAGE, d12.TITLE, d12.CONTROL, d12.PREFERENCE, d12.ALWAYS, None, d12.OFF))
        if iso:
            settings.append((PAGE, LABEL, CONTROL, PREFERENCE, 0, ON_MARKER, 0))
        if plan.af_module:
            from . import f2_z7
            settings.append((f2_z7.SWITCH_PAGE, f2_z7.TITLE, f2_z7.CONTROL,
                             plan.f2_options + 6 * 4, 1, 1, 0))
        elif joystick:
            settings.append((joy.PAGE, joy.TITLE, joy.CONTROL, joy.PREFERENCE, 0, joy.ON_MARKER, 0))
        if af_on:
            settings.append((AF_PAGE, AF_LABEL, AF_CONTROL, af.PREFERENCE, 0, None, 0))
        if wide_area:
            settings.append((wide.PAGE, wide.TITLE, wide.CONTROL, wide.PREFERENCE, 0, wide.ON_MARKER, 0))
    extra_pages = []
    bitmap_ids = firmware.bitmap_ids(len(settings), plan.af_module) if firmware_menu else None
    if getattr(plan, "af_module", False):
        from . import photo_subject_af_z7
        extra_pages = photo_subject_af_z7.install_settings(plan, settings, labels)
        first, count = firmware.bitmap_ids(len(settings), plan.af_module)
        bitmap_ids = first, count + len(plan.photo_af_icons)
    label = install_labels(plan, labels, bitmap_ids)
    common = dict(parent_page=firmware.PAGE if firmware_menu else PARENT_PAGE, default="off", label_lookup=hex(label),
                  journal_record=None if hasattr(plan, "card_save") else 55, journal_schema_records=89, save_request=hex(preferences.save_target(plan)))
    alternate = None
    pages = []
    shared_resolver = focal or joystick or wide_area or firmware_menu
    if af_on:
        controls_ids, choices = AF_CONTROLS, None
        if hasattr(plan, "card_preferences"):
            controls_ids = (AF_CONTROLS[0], AF_CENTER_CONTROL, AF_CONTROLS[1])
            choices = ((AF_MODE_LABEL, "on", af.ON_MARKER),
                       (AF_CENTER_LABEL, "center", af.CENTER_MARKER), (0x233, "off", 0))
        info, alternate = _install_page(
            plan, page=AF_PAGE, label_id=AF_LABEL, controls_ids=controls_ids, choices=choices,
            preference=af.PREFERENCE, on_marker=af.ON_MARKER, pointer=af.PAGE_POINTER,
            clear_gesture=False, defer_getter=True,
        )
        plan.features["af_on_af_c"]["menu"] = common | info | dict(
            row=ROW + 1 + int(focal) + int(wide_area), control=AF_CONTROL,
            preference=hex(preferences.address(plan, af.PREFERENCE)),
            on_marker=hex(af.ON_MARKER),
        )
        pages.append((AF_PAGE, af.PAGE_POINTER, alternate))
    if iso:
        info = _install_page(plan, alternate=alternate, defer_getter=shared_resolver)
        if shared_resolver:
            info, template = info
            pages.append((PAGE, PAGE_POINTER, template))
        plan.features["iso_double_click"]["menu"] = common | info | dict(
            row=ROW + int(focal) + int(wide_area), control=CONTROL,
            preference=hex(preferences.address(plan, PREFERENCE)), on_marker=hex(ON_MARKER),
        )
    if joystick and not getattr(plan, "af_module", False):
        info, template = _install_page(
            plan, page=joy.PAGE, label_id=joy.TITLE, controls_ids=joy.CONTROLS,
            preference=joy.PREFERENCE, on_marker=joy.ON_MARKER, pointer=joy.PAGE_POINTER,
            clear_gesture=False, defer_getter=True,
        )
        plan.features["menu_joystick"]["menu"] = common | info | dict(
            row=ROW + int(iso) + int(af_on) + int(focal) + int(wide_area), control=joy.CONTROL,
            preference=hex(preferences.address(plan, joy.PREFERENCE)), on_marker=hex(joy.ON_MARKER),
        )
        pages.append((joy.PAGE, joy.PAGE_POINTER, template))
    if focal:
        info, template = d12.install_page(plan)
        pages.insert(0, (d12.PAGE, d12.PAGE_POINTER, template))
        plan.features["focal_length"]["menu"] = info | dict(row=d12.ROW + int(wide_area),
                                                            label_lookup=hex(label))
    if wide_area:
        info, template = _install_page(
            plan, page=wide.PAGE, label_id=wide.TITLE, controls_ids=wide.CONTROLS,
            preference=wide.PREFERENCE, on_marker=wide.ON_MARKER, pointer=wide.PAGE_POINTER,
            clear_gesture=False, defer_getter=True,
        )
        pages.insert(0, (wide.PAGE, wide.PAGE_POINTER, template))
        plan.features["wide_area_af"] = dict(menu=common | info | dict(
            row=wide.ROW, control=wide.CONTROL, preference=hex(preferences.address(plan, wide.PREFERENCE)),
            on_marker=hex(wide.ON_MARKER),
        ))
    if firmware_menu:
        pages = firmware.install(plan, settings) + pages + extra_pages
        rows = plan.features["firmware_menu"]["rows"]
        for feature in ("focal_length", "iso_double_click", "af_on_af_c", "menu_joystick", "wide_area_af"):
            if "menu" in plan.features.get(feature, {}):
                info = plan.features[feature]["menu"]
                info.update(parent_page=firmware.PAGE, row=rows[info["control"]])
    if shared_resolver:
        resolver = _install_page_resolver(plan, pages)
        for feature in ("focal_length", "iso_double_click", "af_on_af_c", "menu_joystick", "wide_area_af"):
            if "menu" in plan.features.get(feature, {}):
                plan.features[feature]["menu"]["page_getter"] = hex(resolver)
