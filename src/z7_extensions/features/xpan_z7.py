"""Photo framing and experimental capture areas."""
from ..assembly import constant
from ..card_plan import Hook, relocate
from .iso_double_click_menu_z7 import _assemble, _install_page, invoke


def install(plan, settings, labels):
    page, title = 0x1C7D, 0x7AA8
    if plan.xpan_native:
        labels[title] = (0x291, "Enable more image areas", "启用更多影像区域")
        for i, text in enumerate(("XPAN (65:24)", "4:3  (32x24)", "2X   (18x12)")):
            labels[AREA_LABEL + 2*i] = (0x690, text)
    else:
        labels[title] = (0x291, "XPAN framing 65:24", "XPAN取景65:24")
    pref = plan.wifi_5ghz + 12
    pointer = plan.alloc(bytes(4))
    info, template = _install_page(
        plan, page=page, label_id=title, controls_ids=(title + 2, title + 3),
        preference=pref, on_marker=1, pointer=pointer, clear_gesture=False,
        defer_getter=True, choices=((0x7A83, "on", 1), (0x7A86, "off", 0)))
    info.update(row=len(settings) + 2, preference=hex(pref), control=title + 1)
    settings.append((page, title, title + 1, pref, 0, 1, 0))

    plan.features["xpan"] = dict(menu=info, default=False)
    if not plan.xpan_native:
        install_mask(plan)
    return page, pointer, template


def install_mask(plan):
    # Only the primary publisher reaches this window. Use the resolved
    # buffer immediately before Nikon cleans the cache for scanout.
    site = 0x103FCB72
    stock = bytes.fromhex("6068e7f533f94ff49601")
    if plan.image.read(site, len(stock)) != stock:
        raise ValueError("Unexpected primary canvas publisher")
    entry = plan.alloc(bytes(8))
    plan.xpan_entries = {"xpan_publish": entry}
    target = _assemble(plan, relocate(plan.image, site, stock, instructions={
        site + 6: f"mov r4,r0; {invoke(entry)} mov r0,r4; mov.w r1,#0x4b0000;"
    }))
    plan.photo_af_hooks.append(Hook(site, stock, target))
    plan.features["xpan"].update(site=hex(site), target=hex(target))

    # After the stock GUI walk, while the HUD can still be composited.
    paint = 0x103FCC54
    walk = bytes.fromhex("284698f6e4fd114a00215163")
    if plan.image.read(paint, len(walk)) != walk:
        raise ValueError("Unexpected GUI paint walk")
    post = plan.xpan_entries["xpan_after_paint"] = plan.alloc(bytes(8))
    callback = _assemble(plan, relocate(plan.image, paint, walk, instructions={
        paint + 6: f"push {{r0,lr}}; {invoke(post)} pop {{r0,lr}}; {constant('r2', 0xa1821370)}"
    }))
    plan.photo_af_hooks.append(Hook(paint, walk, callback))
    plan.features["xpan"]["after_paint"] = hex(paint)


def jpeg_only(reg, fallback):
    # C 3.80 property 0x501. The NEF paths share these job constructors,
    # including the camera's embedded preview. Keep all of them native.
    return f"""
        ldr {reg},=0xa24e325c; ldr {reg},[{reg}]; cmp {reg},#2; bne {fallback};
    """


def still_guard(reg, temp, fallback):
    # Only the normal still branch reaches the full-resolution geometry
    # window. Check the same context before choosing secondary sizes.
    return f"""
        {jpeg_only(temp, fallback)}
        ldrb {temp},[{reg}]; cmp {temp},#0; bne {fallback};
        ldrb.w {temp},[{reg},#0x88]; cmp {temp},#0; bne {fallback};
        ldr {temp},[{reg},#0x70]; cmp {temp},#0; bne {fallback};
        ldrb.w {temp},[{reg},#0x190]; cmp {temp},#0; bne {fallback};
        movw {temp},#0x2538; ldrb.w {temp},[{reg},{temp}]; cmp {temp},#0; bne {fallback};
        movw {temp},#0x2811; ldrb.w {temp},[{reg},{temp}]; cmp {temp},#0; bne {fallback};
    """


def install_native(plan):
    """Change one ordinary still job, never the shared area/RAW tables."""
    import struct
    from .grid_z7 import tail

    site = 0x10124A3E
    stock = bytes.fromhex("514695f87001bef009fa")
    sizes = ((8256, 3048), (6192, 2280), (4128, 1520))
    if (plan.image.read(site, len(stock)) != stock or
            plan.image.read(0x11525988, 12) != struct.pack("<6H", 8256, 4640, 6192, 3480, 4128, 2320)):
        raise ValueError("Unexpected C 3.80 still geometry")
    # Match Nikon's horizontal crop fields for 5:4, and use the
    # vertical window/origin for height. Each output is JPEG aligned.
    profiles = (sizes, ((7328, 5496), (5472, 4104), (3648, 2736)),
                ((4128, 2752), (3096, 2064), (2064, 1376)))
    tables = plan.alloc(b"".join(struct.pack("<HH", *size) for group in profiles for size in group))
    paths = []
    for index, outputs in enumerate(profiles, 1):
        area, height = ((4, 4640), (0, 5504), (1, 3600))[index - 1]
        fields = {0x1e: 8256, 0x20: height, 0x22: 8256, 0x24: height,
                  0x26: 16, 0x28: (5520-height)//2, 0x38: 0, 0x3a: 0, 0x3c: 8256, 0x3e: height}
        dx_checks = ""
        if area == 1:
            # DX M has a one-pixel inset on both sides (5406 vs 5408).
            del fields[0x38], fields[0x3c]
            dx_checks = """
                movw r3,#1424; cmp.w r10,#1; it eq; addeq r3,#1;
                ldrh r2,[r4,#0x38]; cmp r2,r3; bne stock;
                movw r3,#5408; cmp.w r10,#1; it eq; subeq r3,#2;
                ldrh r2,[r4,#0x3c]; cmp r2,r3; bne stock;
            """
        checks = " ".join(f"ldrh r2,[r4,#{off}]; movw r3,#{val}; cmp r2,r3; bne stock;"
                          for off, val in fields.items())
        table = tables + (index - 1)*12
        w, h = outputs[0]
        paths.append(f"""
            profile{index}:
            ldrb.w r2,[r5,#0x170]; cmp r2,#{area}; bne stock;
            {constant('r2', 0xa24e3044)} ldr r2,[r2]; cmp r2,#{area}; bne stock;
            {checks} {dx_checks}
            movw r2,#{h}; strh r2,[r4,#0x20]; strh r2,[r4,#0x24]; strh r2,[r4,#0x3e];
            movw r2,#{(5520-h)//2}; strh r2,[r4,#0x28];
            movw r2,#{(8256-w)//2}; strh r2,[r4,#0x38];
            movw r2,#{w}; strh r2,[r4,#0x3c];
            {constant('r0', table)} b apply;
        """)
    code = f"""
        push {{r2,r3}};
        cmp.w r10,#2; bhi stock;
        ldrb.w r2,[r5,#0x191]; cmp r2,r10; bne stock;
        {still_guard('r5','r2','stock')}
        {constant('r2', plan.f2_options + 32)} ldr r2,[r2]; cmp r2,#0; bne stock;
        {constant('r2', 0xa24e1e00)} ldr r2,[r2]; cmp r2,#0; bne stock;
        {constant('r2', plan.wifi_5ghz+12)} ldr r2,[r2]; cmp r2,#1; bne stock;
        {constant('r2', plan.xpan_area)} ldr r2,[r2];
        cmp r2,#1; beq profile1; cmp r2,#2; beq profile2; cmp r2,#3; beq profile3; b stock;
        {''.join(paths)}
        apply: pop {{r2,r3}}; add.w r0,r0,r10,lsl #2;
        {constant('lr', (site+len(stock)) | 1)}
        {tail(site + len(stock))}
        stock: pop {{r2,r3}};
        {relocate(plan.image, site, stock)}
    """
    target = _assemble(plan, code, 1536)
    plan.features["xpan_native"] = dict(site=hex(site), sizes=sizes, area=4, profiles=profiles,
                                         scope="JPEG-only still geometry and live preview", preview_site="0x1023b83a", camera_verified=False)
    return [Hook(site, stock, target), *install_still_consumers(plan, tables), install_crop_xmp(plan, profiles)]


AREA_LABEL, AREA_CONTROL = 0x7BA0, 0x7BA1


def prepare(plan, first):
    """Clone the photo area's 36px mask and Nikon's own uppercase glyphs."""
    from io import BytesIO
    from PIL import Image
    from .iso_double_click_menu_z7 import _words

    def mask(index):
        kind, size, _, _, ptr = plan.image.words(0x10D0B7C0 + 20 * index, 5)
        image = Image.open(BytesIO(plan.image.read(ptr, size)))
        if index in (0x57F, 0x580) and image.mode == "P":
            image = image.point([0, 255] + [0]*254, "L")
        if kind != (0 if index in (0x57F, 0x580) else 0x100) or image.size != (36, 36) or image.mode != "L":
            raise ValueError("Unexpected C 3.80 area icon")
        return image

    frame = mask(0x13E9)
    glyphs = (mask(0x26F).crop((17, 11, 28, 25)), mask(0x53D), mask(0x543),
              mask(0x2C2).crop((5, 5, 31, 31)))
    frame.paste(0, (3, 10, 33, 26))
    for x, glyph in zip((4, 11, 18, 26), glyphs):
        frame.paste(glyph.crop(glyph.getbbox()).resize((7 if x == 18 else 6, 13),
                    Image.Resampling.LANCZOS), (x, 11))
    # Keep Nikon's dashed crop edges, colon and DX's X untouched.
    ratio = mask(0x26D)
    four = ratio.crop((21, 11, 29, 25))
    ratio.paste(four, (8, 11))
    double = mask(0x26E)
    for dst, index, box in ((ratio, 0x580, (21, 11, 29, 25)), (double, 0x57F, (8, 11, 17, 25))):
        glyph = mask(index)
        dst.paste(glyph.crop(glyph.getbbox()).resize((box[2]-box[0], 14), Image.Resampling.LANCZOS), box)
    plan.xpan_icon = first + len(plan.photo_af_icons)
    import struct
    masks = (frame, ratio, double)
    for icon in (*masks, *(m.crop((0, 2, 36, 34)) for m in masks)):
        png = BytesIO()
        icon.save(png, "PNG", optimize=True)
        plan.photo_af_icons.append(_words(0x100, png.tell(), 0, 0, plan.alloc(png.getvalue())))


    plan.crop_entries = {key: plan.alloc(bytes(8)) for key in
                         ("crop_preview", "crop_descriptor", "crop_tile", "crop_current", "crop_apply", "crop_fn", "crop_dial")}
    if plan.xpan_observe:
        del plan.crop_entries["crop_preview"], plan.crop_entries["crop_descriptor"]
    plan.crop_icons = AREA_ICONS + tuple(plan.xpan_icon+i for i in (4, 5, 3))
    plan.crop_strip = plan.alloc(struct.pack("<8H", *plan.crop_icons))
    install_shortcuts(plan)


def _select(plan, reg, wide, fx, dx, first, stride, done):
    code = constant("r0", plan.xpan_area) + " ldr r0,[r0];"
    for i, stock in enumerate((wide, fx, dx)):
        code += f"""
            cmp r0,#{i+1}; bne skip{i};
            movw r3,#{stock}; cmp {reg},r3; bne {done};
            movw {reg},#{first+i*stride}; b {done};
            skip{i}:
        """
    return code


def install_area_page(plan):
    from .iso_double_click_menu_z7 import _words, tail
    im = plan.image
    layout, header, rows, events, count = im.words(0xA187600C, 5)
    if (layout, rows, events, count) != (0x11441898, 0x113ECCC4, 0x11438594, 0x50005):
        raise ValueError("Unexpected photo area menu")
    choices = []
    sources = im.words(events, 5)
    for index, source in enumerate((0, 1, 2, 3, 4, 0, 1, 4)):
        src = sources[source]
        profile = (0, 0, 0, 0, 0, 2, 3, 1)[index]
        # Use the native setter for the underlying 16:9, FX or DX area.
        setter = im.words(src + 6 * 16 + 4, 1)[0]
        if setter != (0x1049D551, 0x1049D56F, 0x1049D55B, 0x1049D565, 0x1049D583)[source]:
            raise ValueError("Unexpected area callback")
        wrapper = _assemble(plan, f"""
            push {{r4,lr}};
            {invoke(setter)} mov r4,r0;
            {constant('r1', plan.xpan_area)} ldr r0,[r1]; cmp r0,#{profile}; beq done;
            movs r0,#{profile}; str r0,[r1]; {invoke(plan.card_save)}
            done: mov r0,r4; pop {{r4,pc}};
        """)
        choices.append(plan.alloc(im.read(src, 320).replace(_words(setter), _words(wrapper | 1))))
    extra = b"".join(_words(AREA_LABEL + 2*i, 0xFFFF, 0xFFFF, 1, 0x1001,
                            plan.xpan_icon + i, AREA_CONTROL + 2*i) for i in (1, 2, 0))
    if im.words(layout + 48, 1) != (8,):
        raise ValueError("Missing native eight-row layout")
    meta = plan.alloc(_words(0x1000, layout + 48, header, plan.alloc(im.read(rows, 140) + extra),
                             plan.alloc(_words(*choices)), 0x80008))
    # The page constructor reads the row count before the enter callback.
    plan.area_meta = meta
    plan.edit(0xA1833E34, _words(meta), "Eight photo area rows", _words(0xA1876008))
    site = 0x10496968
    stock = bytes.fromhex("ab6a8a4805225860a86ac282")
    if im.read(site, len(stock)) != stock:
        raise ValueError("Unexpected photo area initializer")
    target = _assemble(plan, f"""
        {_photo(plan,'r0','removed')}
        {constant('r0', meta)} str r0,[r5,#40];
        {_select(plan, 'r4', 0x15b7, 0x153c, 0x12f4, AREA_CONTROL, 2, 'ready')}
        ready: {tail(site + len(stock))}
        removed: {constant('r0', 0xA1876008)} str r0,[r5,#40];
        {relocate(im, site, stock)}
    """)
    plan.features["xpan_native"].update(icon=plan.xpan_icon, preference=hex(plan.xpan_area),
                                        page=0x33, rows=8, wheel_icons=plan.crop_icons, icons=list(range(plan.xpan_icon, plan.xpan_icon+3)), meta=hex(meta))

    return Hook(site, stock, target)


def observe_area(plan, hook):
    """Clear the card selection when a native shortcut leaves its underlying area."""
    from .grid_z7 import tail
    from dataclasses import replace
    target = _assemble(plan, f"""
        movw r12,#0x402; cmp r0,r12; bne original;
        {constant('r12', plan.xpan_area)} ldr.w r12,[r12]; cmp r12,#0; beq original;
        cmp r12,#1; bne fx; cmp r1,#4; beq original; b clear;
        fx: cmp r12,#2; bne dx; cmp r1,#0; beq original; b clear;
        dx: cmp r1,#1; beq original; clear:
        push.w {{r0-r3,r12,lr}};
        {constant('r2', plan.f2_options + 32)} ldr r2,[r2]; cbnz r2,done;
        {constant('r2', plan.xpan_area)} movs r3,#0; str r3,[r2];
        {invoke(plan.card_save)}
        done: pop.w {{r0-r3,r12,lr}};
        original: {tail(hook.target)}
    """)
    return replace(hook, target=target)


def install_parent_icon(plan):
    """Use the same 36px bitmap in the photo menu's native value slot."""
    site = 0x10494FD4
    stock = bytes.fromhex("606ab1b2002267f7bfff")
    if plan.image.read(site, len(stock)) != stock:
        raise ValueError("Unexpected photo area value renderer")
    target = _assemble(plan, f"""
        {_photo(plan,'r0','draw')}
        {_select(plan, 'r5', 0x13e9, 0x26f, 0x26e, plan.xpan_icon, 1, 'draw')}
        draw: {relocate(plan.image, site, stock)}
    """)
    plan.features["xpan_native"]["parent_icon_site"] = hex(site)
    return Hook(site, stock, target)

# The list order is independent of the persistent profile numbers.
AREA_LABELS = (0x629, 0x362, 0x35F, 0x62A, 0x690, AREA_LABEL+2, AREA_LABEL+4, AREA_LABEL)
AREA_ICONS = (0x1240, 0x123F, 0x123D, 0x123C, 0x123E)


def layout_headers(plan, resource):
    from .release_z7 import selector_headers
    return selector_headers(plan, resource, (0xA186DA5C, 0xA186DF78, 0xA186E668, 0xA186EB84),
                            (0x901, 0x92A), AREA_LABELS, plan.crop_icons,
                            (0, 1, 2, 3, 4, 0, 1, 4), range(5))


def _photo(plan, reg, fail):
    return f"""
        ldr {reg},={plan.wifi_5ghz+12}; ldr {reg},[{reg}]; cmp {reg},#1; bne {fail};
        ldr {reg},={plan.f2_options+32}; ldr {reg},[{reg}]; cmp {reg},#0; bne {fail};
        ldr {reg},=0xa24e1e00; ldr {reg},[{reg}]; cmp {reg},#0; bne {fail};
    """


def layout_gate(plan):
    return f"""
        ldr r1,=0xa20235a8; ldrb r1,[r1]; cmp r1,#3; bne af_layout;
        {_photo(plan,'r1','stock')} b layout; af_layout:
    """


def choice_config(plan):
    from .iso_double_click_menu_z7 import _words
    record = list(plan.image.words(0x112C5110, 8))
    assert record[:4] == [3, 0x402, 0x402, 0x112C5108]
    # Duplicate native values are intentional. Only the UI uses ordinals 5..7.
    pairs = plan.alloc(plan.image.read(0xA186EEF0, 40) + _words(0, 5, 1, 6, 4, 7))
    record[3] = plan.alloc(_words(pairs, 8))
    return f"""
        cmp r1,#3; bne other; {_photo(plan,'r2','other')}
        ldr r0,={plan.alloc(_words(*record))}; bx lr; other:
    """


def tile_refresh(plan):
    # The grid holds a separate five-slot RAM atlas. Restore stock bitmaps
    # before resolving a new area, including after card removal.
    assert plan.image.words(0xA184659C, 25)[2::5] == AREA_ICONS
    return f"""
        ldr r3,=0xa184659c; cmp r0,r3; bne af_tile;
        push {{r0-r2,lr}}; ldr r1,={plan.crop_strip};
        {invoke(plan.crop_entries['crop_tile'])} pop.w {{r0-r2,lr}}; b stock;
        af_tile:
    """


def install_shortcuts(plan):
    from .iso_double_click_menu_z7 import _words, tail
    entries = plan.crop_entries

    def hook(site, expected, code):
        stock = bytes.fromhex(expected)
        if plan.image.read(site, len(stock)) != stock:
            raise ValueError(f"Unexpected area shortcut at {site:#x}")
        target = _assemble(plan, code + " stock: " + relocate(plan.image, site, stock))
        plan.photo_af_hooks.append(Hook(site, stock, target))

    # Submit a private NV12 pair through both native plane writers.
    # r0 and r5 are the byte offsets added to Y and UV respectively.
    if not plan.xpan_observe:
        hook(0x1023B83A, "d6f8e81000220b1820691146", f"""
            cmp r0,#0; bne stock; cmp r5,#0; bne stock;
            mov r0,r6; mov r1,r4; {invoke(entries['crop_preview'])}
            mov r5,r1; b stock;
        """)
    # Widget 0x1b uses the same 36x32 foreground as the i selector.
    # Leave its separate outline (0x1241) and the stock draw call intact.
    hook(0x102F5050, "41f2412000220090", f"""
        {_photo(plan,'r0','stock')} mov r1,r3;
        {_select(plan, 'r1', 0x123e, 0x1240, 0x123f, plan.xpan_icon+3, 1, 'hud')}
        hud: mov r3,r1; b stock;
    """)
    # Keep Nikon's fixed-size five-entry scratch tables intact.
    hook(0x1038852C, "0023e1499df804001a46fff724fdda481838f1f70cfbdd48fff706fe", f"""
        {_photo(plan,'r0','stock')}
        ldrb.w r0,[sp,#4]; cmp r0,#5; bne stock;
        ldr r1,=0xa182e36c; ldr r0,[r1]; cmp r0,#5; bne stock;
        movs r0,#8; str r0,[r1];
        {invoke(entries['crop_current'])} ldr r1,=0xa182992c; str r0,[r1];
        movs r0,#8; ldr r1,={plan.crop_strip}; movs r2,#0; movs r3,#0;
        {invoke(0x10387F82)} ldr r0,=0xa20206e4; {invoke(0x10379B5A)}
        ldr r0,={plan.alloc(_words(*AREA_LABELS))}; {invoke(0x10388154)} {tail(0x10388548)}
    """)
    hook(0x103E2E84, "2de9fe4f2e4d0020", f"""
        {_photo(plan,'r0','stock')}
        ldr r0,=0xa182e36c; ldr r0,[r0]; cmp r0,#8; bne stock;
        {tail(entries['crop_dial'])}
    """)
    # Restore the custom cursor from the card instead of the first matching raw ID.
    hook(0x103DEF70, "4446b8f80210d8f8f421", f"""
        cmp r6,#3; bne stock; ldrh.w r1,[r8,#2]; cmp r1,#8; bne stock;
        mov r4,r8; {invoke(entries['crop_current'])}
        ldr r1,={plan.xpan_area+8}; str r0,[r1]; {invoke(0x103DDE4A)}
        {invoke(entries['crop_current'])} {tail(0x103DEF94)}
    """)
    hook(0x103DDB58, "744805216b460095", f"""
        ldr r0,=0xa20235a8; ldrh r0,[r0,#2]; cmp r0,#8; bne stock;
        mov r0,r2; {invoke(entries['crop_apply'])} {tail(0x103DDC8E)}
    """)
    # The i key restores Nikon's saved property. Also restore its card profile.
    hook(0x103DF56C, "c16a406827f01ef8", f"""
        ldr r1,[r0,#4]; movw r2,#0x402; cmp r1,r2; bne stock;
        ldr r1,=0xa20235a8; ldr r1,[r1]; ldr r2,=0x80003; cmp r1,r2; bne stock;
        ldr r0,={plan.xpan_area+8}; ldr r0,[r0]; {invoke(entries['crop_apply'])} {tail(0x103DF574)}
    """)
    # The native function receives the signed sum of both command dials.
    # Keep its movie branch and the property batch submission unchanged.
    hook(0x10130900, "53462268009028469146f9f784fa", f"""
        cmp.w r8,#0; bne stock; cmp r1,#6; bne stock;
        {_photo(plan,'r2','stock')}
        mov r0,r5; ldr r2,[r4]; mov sb,r2; mov r3,sl;
        {invoke(entries['crop_fn'])} {tail(0x1013090e)}
    """)

def install_still_consumers(plan, tables):
    """Project the active crop into the still descriptor, preserving RAW layout."""
    from .grid_z7 import tail
    hooks = []
    site = 0x101B8B0A
    stock = bytes.fromhex("2182084462821344a082e382")
    if plan.image.read(site, 12) != stock:
        raise ValueError("Unexpected C 3.80 crop rectangle")
    # Limit this to the shooting context at +0x170. The same constructor
    # also serves other operations, including an independent file path.
    target = _assemble(plan, f"""
        strh r1,[r4,#16]; add r0,r1; strh r2,[r4,#18]; add r3,r2;
        strh r0,[r4,#20]; strh r3,[r4,#22];
        ldr r0,[sp,#28]; ldr r1,=0x101b8cbb; cmp r0,r1; beq still;
        ldr r1,=0x10141a81; cmp r0,r1; bne normal;
        still: sub.w r0,r5,#0x170;
        {still_guard('r0','r1','normal')}
        mov r0,r5; mov r1,r4; ldr r2,={tables};
        {invoke(plan.crop_entries['crop_descriptor'])}
        cbz r0,normal; {tail(0x101B8A9A)}
        normal: {tail(0x101B8B16)}
    """)
    hooks.append(Hook(site, stock, target))
    # Secondary JPEG alignment, buffer geometry and resolution consumers.
    # Other uses (AF, playback, menus, movie and the guarded primary job)
    # must keep the original pointer.
    site = 0x101E2E5A
    stock = bytes.fromhex("784a243252f8200000eb8100")
    callers = (0x10124C7E, 0x10125332, 0x101253FA, 0x101256CA, 0x101B9A80, 0x101B9A8C)
    if plan.image.read(site, len(stock)) != stock:
        raise ValueError("Unexpected C 3.80 size lookup")
    # 0x101256ca receives the area substructure, the other callers
    # retain the complete shot context in r4, r5 or r7.
    contexts = ("r7", "r5", "r5", "r5", "r4", "r4")
    accept = " ".join(f"ldr r2,={pc+5}; cmp lr,r2; beq from_{pc:x};" for pc in callers)
    sources = []
    for pc, reg in zip(callers, contexts, strict=True):
        base = "sub.w r2,r5,#0x170" if pc == 0x101256CA else f"mov r2,{reg}"
        sources.append(f"from_{pc:x}: {base}; b still;")
    target = _assemble(plan, f"""
        push {{r3,lr}}; {accept} b stock;
        {''.join(sources)}
        still: cmp r1,#2; bhi stock;
        {still_guard('r2','r3','stock')}
        ldrb.w r3,[r2,#0x170]; cmp r0,r3; bne stock;
        {_photo(plan,'r2','stock')}
        ldr r2,=0xa24e3044; ldr r2,[r2]; cmp r0,r2; bne stock;
        ldr r2,={plan.xpan_area}; ldr r2,[r2]; subs r2,#1; cmp r2,#2; bhi stock;
        ldr r3,={plan.alloc(bytes([4,0,1,0]))}; ldrb r3,[r3,r2]; cmp r3,r0; bne stock;
        ldr r0,={tables}; add.w r2,r2,r2,lsl #1; add r2,r1;
        add.w r0,r0,r2,lsl #2; pop {{r3,pc}};
        stock: pop {{r3,lr}}; {relocate(plan.image, site, stock)}
    """)
    hooks.append(Hook(site, stock, target))
    plan.features["xpan_native"].update(descriptor_site="0x101b8b0a", size_callers=list(map(hex, callers)))
    return hooks


def install_crop_xmp(plan, profiles):
    """Use the Z7's bounded camera-defaults writer. See Z30 issue 38."""
    from .grid_z7 import tail
    site = 0x10192E24
    stock = bytes.fromhex("56a1384600f009f8")
    if (plan.image.read(site, 8) != stock or
            plan.image.read(0x10192F80, 19) != b"</rdf:Description>\0"):
        raise ValueError("Unexpected Z7 XMP closing tag")
    fragments, bounds = [], []
    for profile, (area, width, height) in enumerate(((4, 8256, 4640), (0, 8256, 5504), (1, 5408, 3600)), 1):
        w, h = profiles[profile-1][0]
        left, top = (width-w)/(2*width), (height-h)/(2*height)
        bounds.append((left, top, 1-left, 1-top))
        xml = ('<rdf:Description rdf:about="" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" '
               'crs:HasCrop="True" crs:CropAngle="0" crs:CropConstrainToWarp="0" '
               f'crs:CropLeft="{left:.8f}" crs:CropTop="{top:.8f}" '
               f'crs:CropRight="{1-left:.8f}" crs:CropBottom="{1-top:.8f}"/>').encode("ascii")
        fragments.append(f"""
            cmp r0,#{profile}; bne next{profile}; cmp r2,#{area}; bne done;
            ldr r1,={plan.alloc(xml + bytes(1))}; b append; next{profile}:
        """)
    target = _assemble(plan, f"""
        mov r0,r7; ldr r1,=0x10192f80; {invoke(0x10192E3E)}
        {jpeg_only('r0','done')}
        {_photo(plan,'r0','done')}
        ldr r0,[r7,#8]; cmp r0,#0; bne done;
        ldr r0,[r7,#4]; movw r1,#{len(xml)+1}; cmp r0,r1; bls done;
        ldr r2,=0xa24e3044; ldr r2,[r2]; ldr r0,={plan.xpan_area}; ldr r0,[r0];
        {''.join(fragments)} b done;
        append: mov r0,r7; {invoke(0x10192E3E)}
        done: {tail(site+8)}
    """)
    plan.features["xpan_native"].update(xmp_site=hex(site), xmp_bounds=bounds, xmp_bytes=len(xml))
    return Hook(site, stock, target)
