"""Link the local Z7 photo AF port into the cached card application."""

from pathlib import Path
import sys
import struct

from ..card_plan import Hook
from ..card_relocation import AF_DISPLAY_STATE
from . import firmware_menu_z7 as firmware, wide_area_af_z7 as wide
from . import night_display_z7, wifi_5ghz_z7, xpan_z7
from .iso_double_click_menu_z7 import _assemble, _events, _install_page, _words, tail


H_MENU_ROWS = 12


def prepare(plan, llvm_bin):
    from . import native_chinese_z7

    native_chinese_z7.install(plan.resident)
    scripts = Path(__file__).resolve().parents[4] / "scripts"
    sys.path.insert(0, str(scripts))
    try:
        from build_z7_people_async import compile_pipeline
        from build_z7_wide_people_af import AF_PATCHES, CV_PATCHES, compile_module
        from z7_custom_wide_af import icon_descriptors, live_icon_descriptors, install
    finally:
        sys.path.remove(str(scripts))

    rows = H_MENU_ROWS + int(plan.burst_hpp)
    if plan.burst_hpp:
        plan.hpp_state = plan.alloc(bytes(24))
        plan.hpp_enabled = plan.hpp_state + 20
        plan.hpp_entries = {name: plan.alloc(bytes(8)) for name in
                            ("hpp_apply", "hpp_sync", "hpp_changed", "hpp_step", "hpp_dial", "hpp_set_enabled")}
    plan.photo_af_editor_rows = plan.alloc(bytes(4 * 28))
    state = plan.module_base + getattr(plan, "af_display_state", AF_DISPLAY_STATE) + 0x1000
    # The AF linker checks its NOLOAD section ends before this private buffer.
    plan.config_buffer = state + 0x1000 - 1600
    adapters = compile_module(plan, llvm_bin, beta_only=True, bird=True, custom_wide=True,
                              card_ram=state, legacy_wide=plan.card_preferences[wide.PREFERENCE])
    plan.photo_af_entries = entries = compile_pipeline(plan, llvm_bin, bird=True, custom_wide=True,
                                                       card_ram=state)
    plan.photo_af_hooks = [Hook(site, bytes.fromhex(original), adapters[name])
                           for name, site, original in CV_PATCHES + AF_PATCHES]
    for site, original, function in (
        (0x100B9298, "207fc007", "z7_people_publish_hook"),
        (0x101D61EE, "2de9f04700270e460546", "z7_people_setting_hook"),
        (0x1016E23E, "ff48214660f778fb2846fff752ff", "z7_cycle_publish_hook"),
        (0x101B4964, "1f4930229839bcf755b8", "z7_card_copy_switch_baseline"),
    ):
        plan.photo_af_hooks.append(Hook(site, bytes.fromhex(original), entries[function]))
    plan.photo_af_icons = icon_descriptors(plan)
    first_bitmap, bitmap_count = firmware.bitmap_ids(rows, True)
    first = first_bitmap + bitmap_count
    from . import f2_z7
    plan.photo_af_live_icons = first + len(plan.photo_af_icons)
    plan.photo_af_icons.extend(live_icon_descriptors(plan))
    f2_z7.install_icon(plan, first)
    if getattr(plan, "xpan_native", False):
        xpan_z7.prepare(plan, first)
    plan.subject_eye_plus_icon = _append_subject_icon(plan, "a4-eye-plus.png", first)
    plan.subject_bird_icon = _append_subject_icon(plan, "a4-bird.png", first)
    if hasattr(plan, "hpp_state"):
        from . import release_z7
        release_z7.prepare(plan, first)
    plan.features["photo_subject_af"] = install(plan, entries, card_icons=(first, first + 1))
    plan.features["photo_subject_af"].update(
        functions={name: hex(value) for name, value in entries.items()},
        state_offset=state - plan.module_base, state_bytes=0x1000,
        storage="Z7APP.BIN in cached heap",
        live_icons=list(range(plan.photo_af_live_icons, plan.photo_af_live_icons + 4)),
        subject_icons=dict(eye_plus=plan.subject_eye_plus_icon, bird=plan.subject_bird_icon),
    )
    plan.features["photo_subject_af"]["expected_menu_rows"] = rows


def _append_subject_icon(plan, name, first):
    png = (Path(__file__).with_name("firmware_menu_badges") / name).read_bytes()
    if (png[:8] != b"\x89PNG\r\n\x1a\n"
            or struct.unpack_from(">IIBB", png, 16) != (72, 36, 8, 0)):
        raise ValueError("Unexpected a4 menu icon bitmap")
    plan.photo_af_icons.append(_words(0x100, len(png), 0, 0, plan.alloc(png)))
    return first + len(plan.photo_af_icons) - 1


def install_settings(plan, settings, labels):
    from z7_custom_wide_af import LABELS

    labels.update(LABELS)
    labels.update({
        0x7A80: (0x291, "Enable new AF detection models", "新AF侦测模型"),
        0x7A81: (0x775, "Face and eye detection - enhanced", "脸部和眼部侦测-增强"),
        0x7A82: (0x775, "Bird detection", "鸟类侦测"),
        0x7A83: (0x232, "On", "开启"),
        0x7A86: (0x233, "Off", "关闭"),
    })
    entries = plan.photo_af_entries
    pages = []
    for index, (label, key, setter, options) in enumerate((
        (0x7A72, "z7_custom_wide_enabled", "z7_card_enable_wide", None),
        (0x7A80, "z7_card_subject_enabled", "z7_card_enable_subject",
         ((0x7A83, "on", 1), (0x7A86, "off", 0))),
    )):
        page, control = 0x1C6B + index, 0x7A90 + 4 * index
        pointer = plan.alloc(bytes(4))
        pref = entries[key]
        info, template = _install_page(
            plan, page=page, label_id=label, controls_ids=(control + 1, control + 2),
            preference=pref, on_marker=1, pointer=pointer, clear_gesture=False,
            defer_getter=True, choices=options, apply=entries[setter],
        )
        info.update(parent_control=control, position=len(settings) + 2)
        plan.features["photo_subject_af"].setdefault("h_settings", {})[key] = info
        settings.append((page, label, control, pref, 0, 1, 0))
        pages.append((page, pointer, template))
    pages.append(wifi_5ghz_z7.install_menu(plan, settings, labels))
    pages.extend(night_display_z7.install(plan, settings, labels))
    pages.append(xpan_z7.install(plan, settings, labels))
    if hasattr(plan, "hpp_state"):
        from . import release_z7
        pages.append(release_z7.install_menu(plan, settings, labels))
    if len(settings) != plan.features["photo_subject_af"]["expected_menu_rows"]:
        raise ValueError("The h menu allocation does not match the C1/C2 icon IDs")
    pages.append(_install_size_editor(plan, labels))
    from . import f2_z7
    plan.f2_ram_edits = []
    return pages + f2_z7.install(plan, labels)


def _install_size_editor(plan, labels):
    from z7_custom_wide_af import z8_photo_sizes

    page, title_id, directions_id, actions_id, size_id = 0x1C6F, 0x7AB0, 0x7AB1, 0x7AB2, 0x7B00
    labels.update({
        title_id: (0x1E6, "Adjust AF area size", "调整AF区域大小"),
        directions_id: (0x291, "Left/right: width   Up/down: height", "左右调整宽度，上下调整高度"),
        actions_id: (0x291, "OK: save   MENU: cancel", "OK保存，MENU取消"),
    })
    for index, (width, height) in enumerate(z8_photo_sizes()[0]):
        labels[size_id + index] = (0x291, f"{width} × {height}")
    im = plan.image
    obj = list(im.words(0xA1836F8C, 11))
    meta = list(im.words(obj[10], 7))
    title = list(im.words(meta[2], 12))
    title[0] = title_id

    entries = plan.photo_af_entries
    base = im.words(meta[4], 1)[0]
    overrides = {
        0x231: (0x231, 0, 0, 0x3A1),
        0x25F: (0x25F, entries["z7_card_af_editor_commit"] | 1, 0, 0x3A0),
    }
    for events, dx, dy in (((0x236, 0x250), 0, 1), ((0x237, 0x251), 0, -1),
                           ((0x238, 0x253), -1, 0), ((0x239, 0x252), 1, 0)):
        adjust = _assemble(plan, f"""
            mov.w r0,#{dx}; mov.w r1,#{dy}; {tail(entries["z7_card_af_editor_adjust"])}
        """)
        overrides.update((event, (event, adjust | 1, 0, 0x3A0)) for event in events)
    dispatch = _events(plan, base, 17, overrides)
    absent = 0x1143AC08
    text = plan.alloc(_words(0xFFFFFFFF, 0xFFFFFFFF) + b"".join(
        struct.pack("<4H", 78, top, 702, top + 44) for top in (122, 202, 258)))
    geometry = plan.alloc(_words(4, absent, text, absent))
    rows = plan.photo_af_editor_rows
    plan.put(rows, b"".join(_words(label, 0xFFFF, 0xFFFF, 1, 0x1000, 0, 0x7AB4 + index)
                            for index, label in enumerate((0xFFFF, size_id, directions_id, actions_id))))
    meta[1:6] = [geometry, plan.alloc(_words(*title)), rows,
                 plan.alloc(_words(*([dispatch] * 4))), 0x40004]
    obj[0] = (page << 16) | 2
    obj[4] = plan.alloc(_words(0x104EC719, 0, 0x1040525F, 0, 0))
    obj[10] = plan.alloc(_words(*meta))
    template = plan.alloc(_words(*obj))
    plan.features["photo_subject_af"]["size_editor"] = dict(page=page, size_label_first=size_id, hold_ms=500,
                                                         controls=["multi-selector", "sub-selector"])
    return page, plan.alloc(bytes(4)), template
