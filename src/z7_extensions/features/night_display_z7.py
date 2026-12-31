"""ABI 7 LCD red output and still live-view tone curve."""
from ..card_plan import Hook, relocate
from .iso_double_click_menu_z7 import _assemble, _install_page, invoke


def install(plan, settings, labels):
    pages = []
    plan.night_ram = plan.alloc(bytes(2 * 632 + 4))
    entries = plan.night_entries = {name: plan.alloc(bytes(8)) for name in (
        "night_gamma", "night_upload", "night_set_red", "night_detach")}
    for index, (key, english, chinese, site, expected) in enumerate((
        ("red_night", "Red night mode", "星空红光模式", 0x10242F88, "2de9ff4f424a0d46"),
        ("starlight_view", "Starlight view", "星光视图", 0x100D59C6, "2de9f0410d4604464ff00007"),
    )):
        page, title = 0x1C7B + index, 0x7AA0 + 4 * index
        labels[title] = (0x291, english, chinese)
        pref = plan.wifi_5ghz + 4 * (index + 1)
        pointer = plan.alloc(bytes(4))
        info, template = _install_page(
            plan, page=page, label_id=title, controls_ids=(title + 2, title + 3),
            preference=pref, on_marker=1, pointer=pointer, clear_gesture=False,
            defer_getter=True, choices=((0x7A83, "on", 1), (0x7A86, "off", 0)),
            apply=entries["night_set_red"] if key == "red_night" else None)
        info.update(row=len(settings) + 2, preference=hex(pref), control=title + 1)
        settings.append((page, title, title + 1, pref, 0, 1, 0))
        pages.append((page, pointer, template))

        stock = bytes.fromhex(expected)
        if plan.image.read(site, len(stock)) != stock:
            raise ValueError(f"Unexpected {key} entry at {site:#x}")
        original = relocate(plan.image, site, stock)
        if key == "red_night":
            plan.gamma_original = _assemble(plan, original)
            target = entries["night_gamma"]
        else:
            # Preserve all uploader arguments except the returned root in r1.
            target = _assemble(plan, f"""
                push.w {{r0-r3,r12,lr}}; mov r2,lr;
                {invoke(entries['night_upload'])}
                str r0,[sp,#4]; pop.w {{r0-r3,r12,lr}};
                {original}
            """)
        plan.photo_af_hooks.append(Hook(site, stock, target, enabled_by=pref))
        plan.features[key] = dict(menu=info, default=False, site=hex(site), target=hex(target))
    return pages
