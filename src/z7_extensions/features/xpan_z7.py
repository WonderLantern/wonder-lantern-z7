"""ABI 7 photo framing on the built-in screens."""
from ..assembly import constant
from ..card_plan import Hook, relocate
from .iso_double_click_menu_z7 import _assemble, _install_page, invoke


def install(plan, settings, labels):
    page, title = 0x1C7D, 0x7AA8
    labels[title] = (0x291, "XPAN framing 65:24", "XPAN 取景 65:24")
    pref = plan.wifi_5ghz + 12
    pointer = plan.alloc(bytes(4))
    info, template = _install_page(
        plan, page=page, label_id=title, controls_ids=(title + 2, title + 3),
        preference=pref, on_marker=1, pointer=pointer, clear_gesture=False,
        defer_getter=True, choices=((0x7A83, "on", 1), (0x7A86, "off", 0)))
    info.update(row=len(settings) + 1, preference=hex(pref), control=title + 1)
    settings.append((page, title, title + 1, pref, 0, 1, 0))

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
    plan.features["xpan"] = dict(menu=info, default=False, site=hex(site), target=hex(target))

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
    return page, pointer, template
