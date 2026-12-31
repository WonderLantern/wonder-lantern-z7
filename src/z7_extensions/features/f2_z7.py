"""ABI 7 additions to the Z7's native f2 Custom Controls."""

from pathlib import Path

from .iso_double_click_menu_z7 import _assemble, _events, _hook, _install_page, _words, constant, invoke, tail

TITLE, SWAP, OK, CYCLE = 0x7AC0, 0x7AC1, 0x7AC2, 0x7AC3
PARENT_PAGE, SWITCH_PAGE = 0x161, 0x1C76
DIAL_PAGES = (*range(0x1C70, SWITCH_PAGE), *range(0x1C77, 0x1C7A))
OK_ICON = 0x567
UNMOUNT = 0x10255800
CONTROL = 0x7AC0
LABELS = {
    TITLE: (0x291, "Custom controls (f2)", "f2设置优化"),
    SWAP: (0x291, "Swap main/sub", "改变主/副"),
    OK: (0x284, "OK", "OK"),
    CYCLE: (0x284, "Cycle AF candidates", "切换AF候选点"),
}

# Fn1, Fn2 and Sub-selector center share the same native navigation renderer.
BUTTONS = (
    (0xA1837220, 0x1048, 0, 0x104F0D36, 0x104F0E9C,
     0x104F0EC4, 0x104F0A54, 10, (0x104F78EE, 0x104F797A), (0x104F7950, 0x104F79DC)),
    (0xA18372A4, 0x104C, 1, 0x104F1276, 0x104F13D2,
     0x104F13FA, 0x104F0A64, 8, (0x104F79F4, 0x104F7A72), (0x104F7A5A, 0x104F7AD8)),
    (0xA18373D8, 0x1054, 4, 0x104F1A32, 0x104F1AE0,
     0x104F1B08, 0x104F0A88, 12, (0x104F7BE4, 0x104F7C64), (0x104F7C4C, 0x104F7CCC)),
)

# Stock f2 row label, native assignment, and configuration field.
DIALS = ((0x874, 0x25), (0x4F9, 0x20), (0x4FA, 0x19))
RECORD_DIALS = ((0x874, 0x25), (0x4F9, 0x19), (0x4FA, 0x26))
RECORD_OBJECT = 0xA1837430
RECORD_PROPERTY = 0x1057


def install_icon(plan, first):
    path = Path(__file__).with_name("firmware_menu_badges") / "f2-candidates.png"
    png = path.read_bytes()
    plan.f2_cycle_icon = first + len(plan.photo_af_icons)
    plan.photo_af_icons.append(_words(0x100, len(png), 0, 0, plan.alloc(png)))


def install(plan, labels):
    from ..assembly import assemble
    from ..card_plan import Hook, relocate
    import struct

    im = plan.image
    labels.update(LABELS)
    pages = []
    options = plan.f2_options
    setter = plan.photo_af_entries["z7_card_set_f2_option"]

    enabled, live, removed = (options + index * 4 for index in (6, 7, 8))
    bind_press = plan.photo_af_entries["z7_card_bind_f2_press"]
    release = hasattr(plan, "hpp_state")
    release_icon = 0x11ED
    release_label = 0x7AF0
    icons = (OK_ICON, plan.f2_cycle_icon)
    layout_writes = []

    def hook(site, size, name, code, *, fallback=False):
        window = im.read(site, size)
        if fallback:
            code += " original: " + relocate(im, site, window)
        plan.photo_af_hooks.append(Hook(site, window, _assemble(plan, code), enabled_by=live))

    # The native FAT unmount path clears the mounted byte of its volume
    # record. Observe A: only and leave transition and I/O on the stock path.
    unmount = im.read(UNMOUNT, 10)
    detach = _assemble(plan, f"""
        push {{r2,r3}};
        ldrh r2,[r1,#12]; movw r3,#0x3a41; cmp r2,r3; bne done;
        ldrb r2,[r1,#0x38]; cbz r2,done;
        {constant('r3', removed)} movs r2,#1; str r2,[r3];
        dmb ish;
        push.w {{r0-r3,r12,lr}};
        {invoke(plan.night_entries['night_detach'])}
        pop.w {{r0-r3,r12,lr}};
        done: pop {{r2,r3}};
        {relocate(im, UNMOUNT, unmount)}
    """)
    plan.photo_af_hooks.append(Hook(UNMOUNT, unmount, detach))

    def switch_ram(address, data, message):
        stock = im.read(address, len(data))
        plan.edit(address, data, message, stock)
        plan.f2_ram_edits.append(address)
        for offset in range(0, len(data), 4):
            old, = struct.unpack_from("<I", stock, offset)
            new, = struct.unpack_from("<I", data, offset)
            layout_writes.append((address + offset, old, new))

    apply_switch = _assemble(plan, f"mov r1,r0; movs r0,#6; {tail(setter)}")
    pointer = plan.alloc(bytes(4))
    info, template = _install_page(plan, page=SWITCH_PAGE, label_id=TITLE,
        controls_ids=(0x7AEC, 0x7AED), preference=enabled, on_marker=1, pointer=pointer,
        clear_gesture=False, defer_getter=True, apply=apply_switch,
        choices=((0x7A83, "on", 1), (0x7A86, "off", 0)))
    plan.features["photo_subject_af"]["f2_switch"] = info | {"preference": hex(enabled), "default": "on"}
    pages.append((SWITCH_PAGE, pointer, template))

    # Native child events stop at the stock type-2 page limit (0x3a0).
    # Let the extended destinations reach the same native transition.
    hook(0x104025EC, 8, "Resolve the extended f2 dial event destinations", f"""
        movw r1,#{SWITCH_PAGE}; cmp r0,r1; beq original;
        movw r1,#{DIAL_PAGES[0]}; subs r1,r0,r1; cmp r1,#{DIAL_PAGES[-1] - DIAL_PAGES[0] + 1};
        bhs original;
        {constant('r1', removed)} ldr r1,[r1]; cbnz r1,original;
        mov r1,r0; movs r0,#2; {tail(0x10404C42)}
    """, fallback=True)

    assignment = _assemble(plan, f"""
        {constant('r1', removed)} ldr r1,[r1]; cbnz r1,stock;
        movw r1,#0x1933; cmp r0,r1; beq fn1;
        movw r1,#0x19bc; cmp r0,r1; beq fn2;
        movw r1,#0x1949; cmp r0,r1; bne stock;
        {constant('r0', options + 5 * 4)} b load;
        fn2: {constant('r0', options + 4 * 4)} b load;
        fn1: {constant('r0', options + 3 * 4)}
        load: ldr r0,[r0]; bx lr;
        stock: movs r0,#0; bx lr;
    """)
    # The overview's button bitmap and assignment are separate widgets.
    # Leave the button bitmap to the original painter and replace the value.
    hook(0x104F07FA, 10, "Draw the custom assignment in the overview tile value slot", f"""
        push {{r0,r1}}; ldr r0,[r0]; {invoke(assignment)} cbz r0,stock;
        {f"cmp r0,#3; movw r1,#{release_icon}; beq query;" if release else ""}
        cmp r0,#1; movw r1,#{icons[0]}; beq query; movw r1,#{icons[1]};
        query: str r1,[sp,#4]; ldr r0,[sb,#0x24]; mov r1,r5; movs r2,#0;
        {invoke(0x103FCF5C)} ldr r1,[sp,#4]; add sp,#8; {tail(0x104F092E)}
        stock: pop {{r0,r1}}; b original;
    """, fallback=True)
    hook(0x104F02E8, 8, "Name the custom assignment under the selected button heading", f"""
        ldr r0,[r7]; {invoke(assignment)} cbz r0,original;
        {f"cmp r0,#3; movw sb,#{release_label}; beq label;" if release else ""}
        cmp r0,#1; movw sb,#{OK}; beq label; movw sb,#{CYCLE};
        label: {tail(0x104F03BE)}
    """, fallback=True)

    # Keep the native redraw and header controls. Supply the expanded page
    # offset and geometry before the stock page-transition code rebuilds rows.
    hook(0x104F0AF4, 14, "Use the expanded f2 page offset and geometry", f"""
        cmp r6,#1; bls expanded;
        cmp r6,#4; bne original;
        expanded:
        ldr r1,[r5,#0x28]; ldr r0,[r4,#12]; str r0,[r1,#4];
        movs r2,#7; udiv r0,r8,r2; mul r0,r0,r2;
        {tail(0x104F0B7C)}
    """, fallback=True)
    hook(0x104F09C2, 12, "Show seven pages in the expanded Fn lists", f"""
        cmp r5,#1; bls expanded;
        {constant('r0',0x1065B7A0)} ldr.w r1,[r0,r5,lsl #2]; b draw;
        expanded: movs r1,#7;
        draw: mov r0,r4; {invoke(0x104BD1E8)} {tail(0x104F09CE)}
    """)

    def install_dial_children(rows, events, dials, first_page, prop, press_index=None):
        clear_press = ""
        if press_index is not None:
            clear_press = f"movs r0,#{press_index}; movs r1,#0; {invoke(setter)}"
        for index, (label, assignment) in enumerate(dials):
            row = next(i for i, item in enumerate(rows) if item[0] == label)
            page = DIAL_PAGES[first_page + index]
            apply = _assemble(plan, f"""
                push {{r4,lr}}; mov r4,r0; movw r0,#{prop}; movs r1,#{assignment};
                {invoke(0x104065B0)} {clear_press}
                mov r1,r4; movs r0,#{index}; pop.w {{r4,lr}}; {tail(setter)}
            """)
            control = 0x7AE0 + (page - DIAL_PAGES[0]) * 2
            ptr = plan.alloc(bytes(4))
            _, template = _install_page(plan, page=page, label_id=SWAP,
                controls_ids=(control, control + 1), preference=options + 4 * index,
                on_marker=1, pointer=ptr, clear_gesture=False, defer_getter=True,
                apply=apply, choices=((0x7A83, "on", 1), (0x7A86, "off", 0)))
            pages.append((page, ptr, template))
            # The original Zoom on/off row sets the arrow flag and uses the
            # child-page post action for Right.
            first, second, parent, kind, flags, icon, control = rows[row]
            rows[row] = (first, second, parent, kind, flags | 0x40, icon, control)
            events[row] = _events(plan, events[row], 16, {
                v: (v, 0x10404F89, after, page)
                for v, after in ((0x239, 0), (0x252, 0x10405009), (0x25F, 0))
            })

    shared_events = {}
    def binding_event(template, button, choice):
        if release:
            if choice in shared_events:
                return shared_events[choice]
            identify = f"""
                push {{r4,lr}}; {invoke(0x104061EC)} ldrh r1,[r0,#2];
                movs r0,#0; movw r2,#0x162; cmp r1,r2; beq bind;
                movs r0,#1; movw r2,#0x165; cmp r1,r2; beq bind;
                movs r0,#2;
                bind: pop.w {{r4,lr}};
            """
        else:
            identify = f"movs r0,#{button};"
        handler = _assemble(plan, f"{identify} movs r1,#{choice}; {tail(bind_press)}")
        event = _events(plan, template, 16, {
            key: (key, handler | 1, 0, 0x3A1) for key in (0x239, 0x25F)
        })
        shared_events[choice] = event
        return event

    for button, (obj_addr, prop, group, mark, select, position, nav, nav_size,
                 moves, redraws) in enumerate(BUTTONS):
        obj = im.words(obj_addr, 11)
        page_id = obj[0] >> 16
        meta = im.words(obj[10], 7)
        count = meta[5] & 0xffff
        rows = [im.words(meta[3] + i * 28, 7) for i in range(count)]
        events = list(im.words(meta[4], count))
        position_pointer = (0x104F1284, 0x104F17F4, 0x104F1CFC)[button]
        old_info = im.words(position_pointer, 1)[0]
        group_pointer = 0xA182EF1C + group * 4
        assert old_info == im.words(group_pointer, 1)[0]
        info = [im.words(old_info + 20 * i, 5) for i in range(count)]
        choice = options + (3 + button) * 4
        controls = (0x7AC8 + button * 2, 0x7AC9 + button * 2)

        # Add press actions just after AF-ON, using its native row and event shapes.
        prototype = 2 if group == 4 else 1
        insertion = prototype + 1
        for i, label in enumerate((OK, CYCLE)):
            control = controls[i]
            row = rows[prototype]
            event = binding_event(events[prototype], button, i + 1)
            rows.insert(insertion + i, (label, 0xFFFF, row[2], row[3], 0x1001, icons[i], control))
            events.insert(insertion + i, event)
            info.insert(insertion + i, (control, label, icons[i], *info[prototype][3:]))

        if group != 4:
            install_dial_children(rows, events, DIALS, group * 3, prop, press_index=3 + button)

        release_mark = ""
        if release:
            # Append inside the dial group immediately before None.
            control = 0x7B50 + button
            event = binding_event(events[prototype], button, 3)
            assert rows[-1][0] == 0x282
            rows.insert(-1, (release_label, 0xFFFF, *rows[-2][2:4], 0x1001, release_icon, control))
            events.insert(-1, event)
            info.insert(-1, (control, release_label, release_icon, *info[-2][3:]))
            release_mark = f"cmp r0,#3; movw r4,#{control}; beq selected;"
        sections = [i for i, row in enumerate(rows) if row[3] == 0x13]
        geometries = {None: 0x13D, 0: 0x13C, 5: 0x140}
        for index, entry in enumerate(info):
            page, _ = divmod(index, 7)
            start = page * 7
            heading = next((header - start for header in sections if start <= header < start + 7), None)
            geometry = 0x11441588 + 16 * geometries[heading]
            # The renderer uses the page capacity to index the geometry.
            # It stops at the total row count on the final partial page.
            info[index] = (*entry[:3], geometry, 7 << 16 | page)
        expanded = plan.alloc(b"".join(_words(*entry) for entry in info))
        switch_ram(group_pointer, _words(expanded), "f2 native navigation metadata")
        switch_ram(obj[10] + 12, _words(plan.alloc(b"".join(_words(*row) for row in rows)),
                   plan.alloc(_words(*events)), meta[5] + 2 + int(release)), "f2 rows and dispatch")

        hook(mark, 4, "Select the stored custom press assignment", f"""
            {invoke(0x103E53A2)}
            {constant('r0', choice)} ldr r0,[r0]; cbz r0,stock;
            {release_mark}
            cmp r0,#1; movw r4,#{controls[0]}; beq selected; movw r4,#{controls[1]};
            selected: {tail(select)}
            stock: {tail(mark + 4)}
        """)
        hook(position, 10, "Read f2 entry metadata for the expanded row list", f"""
            {constant('r1', expanded)} add.w r4,r0,r0,lsl #2;
            add.w r4,r1,r4,lsl #2;
            movs r1,#7; udiv r3,r0,r1; mul r3,r3,r1;
            strh r3,[r5,#24]; subs r0,r0,r3; strh r0,[r5,#22];
            {tail(position + 10)}
        """)
        geometry_site = (0x104F0EE0, 0x104F1416, 0x104F1B24)[button]
        hook(geometry_site, 12, "Set geometry for the expanded f2 page", f"""
            ldr r1,[r5,#0x28]; ldr r0,[r4,#12]; str r0,[r1,#4];
            ldrh r0,[r4,#18]; strh r0,[r1,#22];
            {tail(geometry_site + 12)}
        """)
        hook(nav, nav_size, "Search the expanded f2 row list", f"""
            {constant('r0', expanded)} movs r1,#{len(rows)}; movs r2,#20; movs r3,#0;
            {tail(0x104F0A6C)}
        """)
        for direction, site, redraw in zip((-1, 1), moves, redraws):
            skip_from = [(header - direction) % len(rows) for header in sections]
            skips = " ".join(f"cmp r3,#{row}; beq across_header;" for row in skip_from)
            step = "mvn r1,#0" if direction < 0 else "movs r1,#1"
            skip_step = "mvn r1,#1" if direction < 0 else "movs r1,#2"
            hook(site, 10 if site % 4 else 8, "Navigate expanded f2 press and dial rows", f"""
                push {{r0-r6,lr}}; {invoke(0x104061EC)} mov r4,r0;
                ldrh r3,[r4,#22]; ldrh r1,[r4,#24]; add r3,r1;
                {constant('r2', expanded)} add.w r1,r3,r3,lsl #2;
                add.w r2,r2,r1,lsl #2; ldrh r2,[r2,#16];
                {skips}
                {step}; b move;
                across_header: {skip_step};
                move: movs r3,#{group}; {invoke(0x104F0A04)} {tail(redraw)}
            """)
        plan.features["photo_subject_af"].setdefault("f2", {})[str(prop)] = {
            "page": page_id, "press_controls": controls, "icons": icons,
        }

    # The photo movie-record button already has all three dial assignments.
    # Keep its native row order, navigation tables and selection handling.
    record_meta = im.words(RECORD_OBJECT, 11)[10]
    rows_ptr, events_ptr, counts = im.words(record_meta + 12, 3)
    count = counts & 0xFFFF
    rows = [im.words(rows_ptr + i * 28, 7) for i in range(count)]
    events = list(im.words(events_ptr, count))
    install_dial_children(rows, events, RECORD_DIALS, 6, RECORD_PROPERTY)
    switch_ram(record_meta + 12, _words(plan.alloc(b"".join(_words(*row) for row in rows)),
               plan.alloc(_words(*events))), "f2 movie-record rows and dispatch")

    def write_layout(use_expanded):
        return " ".join(f"{constant('r0', address)} {constant('r1', new if use_expanded else old)} str r1,[r0];"
                        for address, old, new in layout_writes)

    apply_layout = _assemble(plan, f"""
        {constant('r0', live)} ldr r0,[r0]; cmp r0,#0; beq.w stock;
        {write_layout(True)} dmb ish; bx lr;
        stock: {write_layout(False)} dmb ish; bx lr;
    """)
    plan.put(plan.f2_layout_apply, assemble(tail(apply_layout), plan.f2_layout_apply, 8))
    return pages
