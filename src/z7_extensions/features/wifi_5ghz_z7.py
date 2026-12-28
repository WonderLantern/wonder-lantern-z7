"""Use the Z30 US country request on the Z7's native Wi-Fi init path."""

from ..assembly import assemble, constant

SETTINGS_SLOT = 29
PAGE, TITLE, CONTROL = 0x1C7A, 0x7A98, 0x7A99
CHOICES = (0x7A9A, 0x7A9B)
SITE = 0x102CE110
STOCK = bytes.fromhex("71489df800100838")


def install_menu(plan, settings, labels):
    from .iso_double_click_menu_z7 import _install_page

    labels[TITLE] = (0x291, "5 GHz Wi-Fi (US)")
    pointer = plan.alloc(bytes(4))
    info, template = _install_page(
        plan, page=PAGE, label_id=TITLE, controls_ids=CHOICES, preference=plan.wifi_5ghz,
        on_marker=1, pointer=pointer, clear_gesture=False, defer_getter=True,
        choices=((0x7A83, "on", 1), (0x7A86, "off", 0)),
    )
    info.update(control=CONTROL, row=len(settings) + 1, preference=hex(plan.wifi_5ghz))
    settings.append((PAGE, TITLE, CONTROL, plan.wifi_5ghz, 0, 1, 0))
    plan.features["wifi_5ghz"] = dict(menu=info, default=False, country="US", revision=-1)
    return PAGE, pointer, template


def install_hook(plan):
    from ..card_plan import Hook, relocate

    if plan.image.read(SITE, len(STOCK)) != STOCK:
        raise ValueError("Unexpected Z7 Wi-Fi country request window")
    # The getter succeeded and left its record on the caller's stack. The
    # displaced instructions reload r0 and r1 and set the original flags.
    card_removed = plan.f2_options + 8 * 4
    code = f"""
        {constant('r0', card_removed)} ldr r0,[r0]; cbnz r0,original;
        ldr r0,[sp]; movw r1,#0x4141; cmp r0,r1; bne original;
        movw r0,#0x5355; str r0,[sp];
        mov.w r0,#-1; str r0,[sp,#4];
        original: {relocate(plan.image, SITE, STOCK)}
    """
    target = plan.alloc(assemble(code, plan.address, 96))
    plan.features["wifi_5ghz"].update(site=hex(SITE), target=hex(target))
    return Hook(SITE, STOCK, target, enabled_by=plan.wifi_5ghz)
