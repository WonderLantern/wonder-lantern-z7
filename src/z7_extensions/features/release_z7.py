"""Native photo release controls for the optional ABI 7 H++ build."""
from io import BytesIO
import struct
from PIL import Image, ImageChops
from .iso_double_click_menu_z7 import _assemble, _install_page, _words, invoke, tail
from . import burst_z7

TITLE, HPP = 0x7AF0, 0x7AF1
LABELS = (0x454, 0x457, 0x456, 0x73A, HPP, 0x20C)


def prepare(plan, first):
    from ..card_plan import Hook, relocate
    im = plan.image
    if im.words(burst_z7.FAST_ROW, 6) != burst_z7.STOCK or im.words(0xA1843CD0, 1) != (0x1467,):
        raise ValueError("Unexpected release resources")

    def stock(icon):
        kind, size, _, _, address = im.words(0x10D0B7C0 + 20 * icon, 5)
        image = Image.open(BytesIO(im.read(address, size)))
        assert kind == 0x100 and image.mode == "L" and image.size == ((68, 36) if icon in (0x1466, 0x1468) else (64, 32))
        return image

    high, plus = stock(0x1465), stock(0x1467)
    assert ImageChops.difference(high, plus).getbbox() == (56, 0, 64, 8)
    # Keep the native 64-pixel mask, including the H and stacked frames.
    icon = plus.copy()
    icon.paste(plus.crop((56, 0, 64, 8)), (56, 10))
    out = BytesIO()
    icon.save(out, "PNG", optimize=True)
    plan.hpp_icon = first + len(plan.photo_af_icons)
    plan.photo_af_icons.append(_words(0x100, out.tell(), 0, 0, plan.alloc(out.getvalue())))
    # The live status bar uses a separate 68x36 outline behind the 64x32 glyph.
    outline = stock(0x1468)
    assert ImageChops.difference(stock(0x1466), outline).getbbox() == (58, 0, 68, 12)
    outline.paste(outline.crop((58, 0, 68, 12)), (58, 10))
    out = BytesIO()
    outline.save(out, "PNG", optimize=True)
    plan.photo_af_icons.append(_words(0x100, out.tell(), 0, 0, plan.alloc(out.getvalue())))
    plan.release_icons = (0x11ED, 0x1474, 0x1465, 0x1467, plan.hpp_icon, 0xE89)
    entries = plan.hpp_entries

    def hook(site, size, source):
        original = im.read(site, size)
        guard = f"""
            push {{r0}}; ldr r0,={plan.hpp_enabled}; ldr r0,[r0];
            cbz r0,hpp_disabled; pop {{r0}}; b hpp_enabled;
            hpp_disabled: pop {{r0}}; hpp_disabled_replay: {relocate(im, site, original)}
            hpp_enabled:
        """
        plan.photo_af_hooks.append(Hook(site, original, _assemble(plan, guard + source)))

    assert im.words(0x1064D610 + 4 * 0x33, 1) == (0xA18284DC,)
    assert im.words(0xA18284DC + 0x28, 2) == (2, 0xA182847C)
    assert im.read(0x1064D5F2, 4) == struct.pack("<HH", 0x1468, 0x1467)
    hook(0x102F6D16, 14, f"""
        cmp r0,#7; bne original; ldr r1,={plan.hpp_state+8}; ldr r1,[r1]; cbz r1,original;
        movw r0,#{plan.hpp_icon+1}; movw r3,#{plan.hpp_icon}; movs r1,#1; {tail(0x102F6D24)}
        original: ldr r1,=0x1064d5d6; add.w r2,r1,r0,lsl #2;
        ldrh.w r0,[r1,r0,lsl #2]; movs r1,#1; ldrh r3,[r2,#2]; {tail(0x102F6D24)}
    """)
    # The two native release layouts replace the timer bitmap dynamically.
    # It is now the sixth widget. Never overwrite H++ with the current delay.
    assert im.read(0x103DAE3C, 2) == b"\x04\x2d"
    hook(0x103DAE3C, 8, f"""
        cmp r5,#5; beq timer; {tail(0x103DAE9E)}
        timer: {invoke(0x103DFF60)} {tail(0x103DAE44)}
    """)
    # The original selector maintains separate CL and timer arrow widgets
    # at indices 1 and 4. Map six-choice cursors back to these two slots.
    arrow_map = "cmp {r},#5; it eq; moveq {r},#4; beq mapped_{r}; cmp {r},#1; it ne; movne {r},#0; mapped_{r}:"
    hook(0x103D5EDA, 12, f"""
        cmp r1,#0x1d; beq map; cmp r1,#0x46; bne draw;
        map: {arrow_map.format(r='r0')}
        draw: movs r3,#5; ldr r2,=0xa182e00c; udiv r4,r0,r3;
        ldr r8,=0xa2023510; cmp r1,#0x1d; {tail(0x103D5EE8)}
    """)
    hook(0x103D8048, 12, f"""
        cmp r0,#0x1d; beq map; cmp r0,#0x46; bne draw;
        map: {arrow_map.format(r='r4')} {arrow_map.format(r='r1')}
        draw: movs r0,#5; udiv r3,r4,r0; udiv r2,r1,r0;
        movs r5,#0; {tail(0x103D8054)}
    """)
    # Shift the native arrow rectangles by the same amount as each icon.
    def arrow_rectangles(address):
        rectangles = list(struct.unpack("<20h", im.read(address, 40)))
        for index in (0, 2, 3):
            rectangles[index*4:index*4+4] = (0, 0, 0, 0)
        for index, delta in ((1, -30), (4, 10)):
            rectangles[index*4] += delta
            rectangles[index*4+2] += delta
        return plan.alloc(struct.pack("<20h", *rectangles))

    normal, alternate = (arrow_rectangles(a) for a in (0x112C1378, 0x112C13A0))
    hook(0x103DACC4, 8, f"""
        ldr r2,[r7,#0x68]; ldrb r2,[r2]; cmp r2,#0x1d; beq release;
        cmp r2,#0x46; bne draw;
        release: ldr r2,=0x112c13a0; cmp r0,r2; beq alt;
        ldr r0,={normal}; b draw;
        alt: ldr r0,={alternate};
        draw: movs r2,#8; add.w r1,r0,r6,lsl #3; add r0,sp,#0xc;
        {tail(0x103DACCC)}
    """)
    # Nikon's footer shows the Down/Details action for CL and self-timer.
    for site, size in ((0x1038C2A2, 10), (0x10410498, 8)):
        hook(site, size, f"""
            cmp r0,#0x1d; beq release; cmp r0,#0x46; beq release;
            b hpp_disabled_replay;
            release: push {{r4,lr}}; {invoke(0x103DD558)}
            cmp r0,#5; beq details; cmp r0,#1; beq details;
            movs r0,#0; pop {{r4,pc}};
            details: movs r0,#1; pop {{r4,pc}};
        """)
    # Both native Down handlers use the same release index as the footer.
    for site, page, offset, cl, timer, other in (
            (0x103877E8, 0xA18298B8, 1, 0x1038782E, 0x10387832, 0x10387822),
            (0x1040D3C0, 0xA182CF94, 2, 0x1040D3FC, 0x1040D400, 0x1040D3F0)):
        hook(site, 8, f"""
            ldr r1,={page}; ldrb r1,[r1,#{offset}]; cmp r1,#0x1d; beq release;
            b hpp_disabled_replay;
            release: push {{r4,lr}}; {invoke(0x103DD558)} movs r4,#0;
            cmp r0,#1; bne check_timer; {tail(cl)}
            check_timer: cmp r0,#5; bne no_details; {tail(timer)}
            no_details: {tail(other)}
        """)
    # Only the 0x2c case of the native commit handler. Leave CL and timer children alone.
    hook(0x103DD6D6, 10, f"""
        ldr r1,=0xa20235a8; ldrb r1,[r1]; cmp r1,#0x2c; bne stock;
        ldr r0,=0xa182e308; ldr r0,[r0]; {tail(entries['hpp_apply'])}
        stock: b hpp_disabled_replay;
    """)
    hook(0x103DE726, 10, f"""
        str.w r0,[r6,#0x1f4]; ldrb r1,[r6]; cmp r1,#0x2c; bne native;
        {invoke(entries['hpp_sync'])} mov r4,r0;
        native: {invoke(0x1030119E)} cmp r0,#0; {tail(0x103DE730)}
    """)
    # The original sub-dial path handles CL speed and self-timer duration.
    hook(0x103E03C6, 10, f"""
        mov r0,r5; {invoke(entries['hpp_step'])} uxtb sb,r0; lsrs r2,r0,#8;
        movs r0,#6; {tail(0x103E054A)}
    """)
    # Native horizontal release wheel. Supply a sixth icon, label and
    # sub-dial descriptor, retaining the stock L and timer submenus.
    assert im.words(0xA1870424, 5) == LABELS[:4] + LABELS[5:]
    wheel_icons = plan.alloc(struct.pack("<6H", *plan.release_icons))
    titles = plan.alloc(_words(*LABELS))
    flags = plan.alloc(_words(*([1]*6)))
    children = plan.alloc(bytes(120))
    hook(0x1038A9D0, 10, f"""
        {invoke(entries['hpp_sync'])} ldr r1,=0xa182992c; movs r2,#1; {tail(0x1038A9DA)}
    """)
    hook(0x1038A9F2, 12, f"""
        movs r0,#6; ldr r1,={wheel_icons}; ldr r2,={children}; ldr r3,={flags};
        {invoke(0x10387F82)} {tail(0x1038A9FE)}
    """)
    hook(0x1038AA12, 10, f"""
        ldr r1,={wheel_icons}; strh r0,[r1,#10]; {invoke(0x1038A884)}
        ldr r0,={children}; ldr r1,=0xa201fee0; movs r2,#80; {invoke(0x10170A18)}
        ldr r0,={children+80}; ldr r1,=0xa201ff1c; movs r2,#40; {invoke(0x10170A18)}
        ldr r0,=0xa20206fc; {tail(0x1038AA1C)}
    """)
    hook(0x1038AA1C, 12, f"""
        subs r0,#0x18; {invoke(0x10379B5A)} ldr r0,={titles}; {invoke(0x10388154)} {tail(0x1038AA28)}
    """)
    hook(0x1038A918, 8, f"""
        ldr r0,={children+108}; ldr r0,[r0]; ldr r1,=0xa1870400;
        ldrh.w r1,[r1,r0,lsl #1]; ldr r2,={wheel_icons}; ldrh r2,[r2,#10];
        cmp r1,r2; it eq; bxeq lr; movs r0,#5; {tail(0x1037A3D6)}
    """)
    hook(0x1038A944, 12, f"""
        beq low; cmp r5,#5; bne done; ldr r0,=0xa187044c; b load;
        low: ldr r0,=0xa1870438; load: ldr.w r0,[r0,r4,lsl #2]; {tail(0x1038A950)}
        done: {tail(0x1038A95C)}
    """)
    plan.features["burst_hpp"] = dict(enabled_offset=plan.hpp_enabled - plan.module_base, state_offset=plan.hpp_state - plan.module_base,
        entries={k: v - plan.module_base for k, v in entries.items()}, icons=plan.release_icons,
        outline=plan.hpp_icon+1, request_ms=80, stock_ms=burst_z7.STOCK, camera_verified=False)


def layout_headers(plan, resource):
    return selector_headers(plan, resource, (0xA186DB94, 0xA186E0B0, 0xA186E7A0, 0xA186ECBC),
                            (0x91D, 0x946), LABELS, plan.release_icons, (0, 1, 2, 3, 3, 4), (0, 1, 2, 3, 5))


def selector_headers(plan, resource, addresses, kinds, labels, icons, sources, original):
    """Clone the five native widgets into the same 600-unit selector strip."""
    n = len(sources)
    im = plan.image
    headers = {}
    for address in addresses:
        kind, ptr, count = im.words(address, 3)
        assert kind in kinds and count == 16
        options = [im.words(ptr + 8*i, 2) for i in range(count)]
        assert all(o == (0, 0) for o in options[8:3+n])
        title_row = list(im.words(options[0][0], 5))
        title = list(im.words(title_row[0], 9))
        rows = [list(im.words(options[i][0], 5)) for i in range(3, 8)]
        first = im.words(rows[0][1], 9)
        for variant, values, style in ((title, labels, 1), (first, icons, 0)):
            assert variant[2] == 5
            assert tuple(im.words(variant[1]+20*i, 5)[2] for i in range(5)) == tuple(values[i] for i in original)
        title[1:3] = resource(b''.join(_words(i, 1, v, 0, 0) for i,v in enumerate(labels))), n
        title_row[0] = resource(_words(*title))
        options[0] = (resource(_words(*title_row)), 1)
        atlas = resource(b''.join(_words(i, 0, v, 0, 0) for i,v in enumerate(icons)))
        for i, source in enumerate(sources):
            row = rows[source].copy()
            variant = list(im.words(row[1], 9))
            variant[1:3] = atlas, n
            for field in range(3, 7):
                if not first[field]:
                    continue
                x, y, right, bottom = struct.unpack("<4h", im.read(first[field], 8))
                center = (x + right)//2 - 60 + (2*i+1)*300//n
                half = min(300//n - 2, (right-x)//2)
                variant[field] = resource(struct.pack("<4h", center-half, y, center+half, bottom))
            row[1] = resource(_words(*variant))
            options[i+3] = (resource(_words(*row)), 1)
        headers[address] = _words(kind, resource(b''.join(_words(*o) for o in options)), count)
    return headers


def install_menu(plan, settings, labels):
    labels[TITLE] = (0x291, "Release mode", "释放模式")
    label, control = 0x7AF2, 0x7AF3
    labels[label] = (0x291, "High-speed continuous H++", "高速连拍H++")
    labels[HPP] = (0x73A, "High-speed continuous(12.5fps)", "高速连拍(12.5fps)")
    pointer = plan.alloc(bytes(4))
    page = 0x1C7E
    preference = plan.hpp_enabled
    info, template = _install_page(plan, page=page, label_id=label, controls_ids=(0x7B40, 0x7B41),
        preference=preference, on_marker=1, pointer=pointer, clear_gesture=False,
        defer_getter=True, choices=((0x7A83, "on", 1), (0x7A86, "off", 0)),
        apply=plan.hpp_entries["hpp_set_enabled"])
    settings.append((page, label, control, preference, 0, 1, 0))
    info.update(parent_control=control, row=len(settings) + 1)
    plan.features["burst_hpp"]["menu"] = info
    return page, pointer, template
