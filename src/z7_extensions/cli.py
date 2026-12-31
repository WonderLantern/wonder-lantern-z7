"""Build the Z7 C 3.80 card module and resident loader."""

import argparse
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import struct

from . import card_loader, card_plan, card_relocation
from .features.display_type_a_z7 import build as compose, llvm_renderer
from .features import burst_z7, frame_hold_z7, fx_image_area_z7, jpeg_trace_z7, wide_area_af_z7, wifi_5ghz_z7


def build_artifacts(source, llvm_bin=None, *, action="build", jpeg_trace=False, cached_module=False,
                    fx_image_area=False, photo_subject_af=False, release_version=None, burst_80ms=False, burst_hpp=False,
                    frame_hold=False, evf_frame_hold=False, open_gate_probe=False, xpan_native=False, xpan_observe=False,
                    wifi_ap=False):
    if wifi_ap and not photo_subject_af:
        raise ValueError("--wifi-ap requires --photo-subject-af")
    if xpan_observe and not xpan_native:
        raise ValueError("--xpan-observe requires --xpan-native")
    if xpan_native and (not photo_subject_af or jpeg_trace or fx_image_area or frame_hold or
                        evf_frame_hold or burst_hpp or burst_80ms or open_gate_probe):
        raise ValueError("--xpan-native requires --photo-subject-af without other experiments")
    if open_gate_probe and (not photo_subject_af or jpeg_trace or fx_image_area):
        raise ValueError("--open-gate-probe requires --photo-subject-af without JPEG or FX experiments")
    frame_hold = frame_hold or evf_frame_hold
    frame_bytes = frame_hold_z7.buffer_size(evf_frame_hold) if frame_hold else 0
    if xpan_native and not xpan_observe:
        frame_bytes = 2 * frame_hold_z7.buffer_size(True)
    if frame_hold and (not photo_subject_af or jpeg_trace or fx_image_area):
        raise ValueError("--frame-hold requires --photo-subject-af without JPEG trace or FX experiments")
    if burst_hpp and (not photo_subject_af or burst_80ms or jpeg_trace or fx_image_area or open_gate_probe):
        raise ValueError("--burst-hpp requires photo AF without other timing or diagnostic experiments")
    if burst_80ms and (not photo_subject_af or jpeg_trace or fx_image_area):
        raise ValueError("--burst-80ms requires --photo-subject-af without JPEG trace or FX experiments")
    tool_path = str(llvm_bin) if llvm_bin is not None else None
    clang, lld = (shutil.which(program, path=tool_path) for program in ("clang", "ld.lld"))
    if not clang or not lld:
        raise ValueError("Install Clang and LLD, or specify --llvm-bin")
    if release_version is not None and (not photo_subject_af or
            not re.fullmatch(r"v[0-9]+(?:\.[0-9]+){1,2}(?:-[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)?", release_version)
            or len(release_version) > 24):
        raise ValueError("--release-version requires --photo-subject-af and a version such as v2.2")
    if photo_subject_af:
        release_version = release_version or "v2.2"
        cached_module = True
    abi = (card_relocation.AF_ABI if photo_subject_af else
           card_relocation.ABI if cached_module else card_plan.ABI)
    slots = card_relocation.AF_SLOTS if photo_subject_af else card_plan.SLOTS
    af_file_limit = card_relocation.AF_MAX_FILE
    diagnostic_layout = {}
    if xpan_native:
        slots, af_file_limit = 136, (0x5a000 if xpan_observe else 0x58000)
        diagnostic_layout = {"staging_file_limit": af_file_limit}
    if photo_subject_af and jpeg_trace:
        slots = card_relocation.AF_JPEG_SLOTS
        af_file_limit = card_relocation.AF_JPEG_MAX_FILE
        diagnostic_layout = {"staging_file_limit": af_file_limit}
    if frame_hold and not burst_hpp:
        # ABI 8 includes two HUD publication hooks in the base photo build.
        slots, af_file_limit = 124, 0x56000
        diagnostic_layout = {"staging_file_limit": af_file_limit}
    if burst_hpp:
        # Frame hold adds three display-writer dispatches to the H++ build.
        slots, af_file_limit = (140 if frame_hold else 138), 0x58000
        diagnostic_layout = {"staging_file_limit": af_file_limit}
    if wifi_ap:
        slots += 1
        diagnostic_layout = {"staging_file_limit": af_file_limit}
    af_state = 0x58000 if xpan_observe else 0x56000 if xpan_native else 0x55000 if burst_hpp else card_relocation.AF_DISPLAY_STATE
    renderer = (llvm_renderer(llvm_bin, component="cached", cached_state=af_state)
                if photo_subject_af else None)

    def compose_module(base):
        class LinkedCardPlan(card_plan.CardPlan):
            def __init__(self, source, platform):
                super().__init__(source, platform, module_base=base, slots=slots, af_module=photo_subject_af)
                self.firmware_menu = cached_module
                self.release_version = release_version
                self.burst_hpp = burst_hpp
                self.xpan_native = xpan_native
                self.xpan_observe = xpan_observe
                self.af_display_state = af_state
                if xpan_native:
                    self.xpan_area = self.alloc(bytes(12))

        plan, features = compose(source, llvm_bin, af_on_af_c=True, focal_length=True,
                                 playback_joystick=True, plan_class=LinkedCardPlan,
                                 resident_horizon=not cached_module, cached_horizon=cached_module,
                                 renderer_for_address=renderer)
        hooks = wide_area_af_z7.install(plan, clang, lld)
        if photo_subject_af:
            replaced = {hook.site for hook in plan.photo_af_hooks}
            hooks = [hook for hook in hooks if hook.site not in replaced] + plan.photo_af_hooks
            hooks.append(wifi_5ghz_z7.install_hook(plan))
            if wifi_ap:
                hooks.append(wifi_5ghz_z7.install_ap(plan, clang, lld))
        if xpan_native:
            from .features import xpan_z7
            if xpan_observe:
                features["xpan_native"] = dict(scope="passive diagnostics", camera_verified=False)
            else:
                hooks.extend(xpan_z7.install_native(plan))
            hooks.append(xpan_z7.install_area_page(plan))
            hooks.append(xpan_z7.install_parent_icon(plan))
            setter = next(i for i, hook in enumerate(hooks) if hook.site == 0x101D61EE)
            hooks[setter] = xpan_z7.observe_area(plan, hooks[setter])
        if open_gate_probe:
            plan.og_shadow = plan.alloc(bytes(1632))
            plan.og_entries = {name: plan.alloc(bytes(8)) for name in
                               ("og_prepare", "og_expand_isp", "og_crop_avc")}
            features["open_gate_probe"] = dict(shadow_offset=plan.og_shadow - base,
                                               entries={k: v - base for k, v in plan.og_entries.items()},
                                               recording_enabled=False, storage="Z7APP.BIN")
        if frame_hold:
            hooks.extend(frame_hold_z7.install(plan, evf_frame_hold))
        if fx_image_area:
            hooks = fx_image_area_z7.install(plan) + hooks
        hooks, native_data, state_size = card_plan.layout(plan, hooks)
        if burst_80ms:
            features["burst_interval"] = burst_z7.install(plan, native_data)
        if jpeg_trace or xpan_observe:
            hooks = jpeg_trace_z7.install(plan, hooks, clang, lld)
        return plan, features, hooks, native_data, state_size

    plan, features, hooks, native_data, state_size = compose_module(card_plan.MODULE)
    contract, contract_digest = card_plan.loader_contract(hooks, native_data, state_size, abi=abi, slots=slots,
                                                         frame_bytes=frame_bytes, **diagnostic_layout)
    report = {
        "abi": abi,
        "contract_sha256": contract_digest.hex(),
        "contract_id": contract[:card_plan.DIGEST_SIZE].hex(),
        "dispatch_slots": len(hooks),
        "features": features,
        "camera_verified": False,
    }
    if photo_subject_af and action != "loader":
        report["release_version"] = release_version
    if jpeg_trace or burst_hpp or xpan_native or frame_hold or wifi_ap:
        report["dispatch_capacity"] = slots
    eg = app = None
    if action != "loader":
        if cached_module:
            image = card_plan.module_image(plan, hooks, native_data, state_size, contract, clang, lld, abi=abi)
            alternate, _, other_hooks, other_data, other_size = compose_module(card_relocation.PROBE_BASE)
            if (contract, contract_digest) != card_plan.loader_contract(
                    other_hooks, other_data, other_size, abi=abi, module_base=alternate.module_base,
                    slots=slots, frame_bytes=frame_bytes, **diagnostic_layout):
                raise ValueError('Changing the link address changed the Z7APP contract')
            probe = card_plan.module_image(alternate, other_hooks, other_data, other_size, contract, clang, lld, abi=abi)
            display_state = af_state if photo_subject_af else card_relocation.DISPLAY_STATE
            if len(image) > display_state:
                raise ValueError(f"Card image requires {len(image)} bytes before display state at {display_state}")
            fixups = card_relocation.relocation_table(
                image, probe, plan.module_base, code_offset=card_plan.HEADER + 4 * slots,
                state=display_state,
                capacity=af_state + card_relocation.AF_STATE_BYTES if photo_subject_af else card_relocation.IMAGE_CAPACITY,
            )
            count = len(fixups) // 4
            app = card_plan.seal(image[:52] + struct.pack('<I', count) + image[56:] + fixups,
                                 limit=af_file_limit if photo_subject_af else card_plan.MAX_FILE)
            report['relocations'] = count
        else:
            app = card_plan.package(plan, hooks, native_data, state_size, contract, clang, lld)
        report.update(card_sha256=hashlib.sha256(app).hexdigest(), card_bytes=len(app))
    if action != "module":
        eg, loader_report = card_loader.build_loader(plan.source, hooks, contract, clang, lld,
                                                     resident=plan.resident, abi=abi,
                                                     frame_bytes=frame_bytes, af_slots=slots,
                                                     af_file_limit=af_file_limit, af_display_state=af_state)
        report.update(loader_report, features=features)
    return eg, app, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("build", "module", "loader"):
        command = sub.add_parser(action)
        command.add_argument("--source", required=True, type=Path)
        command.add_argument("--output", required=True, type=Path, help="A new output directory")
        command.add_argument("--llvm-bin", type=Path)
        command.add_argument("--jpeg-trace", action="store_true", help="Build an experimental JPEG trace pair")
        command.add_argument("--cached-module", action="store_true", help="Build the experimental ABI 6 cached-heap pair")
        command.add_argument("--photo-subject-af", action="store_true", help="Build the cached photo subject and C1/C2 card pair")
        command.add_argument("--open-gate-probe", action="store_true",
                             help="ABI 8 Open Gate receiver and sensor checks only, no recording changes")
        command.add_argument("--frame-hold", action="store_true",
                             help="Experimental ABI 8 rear LCD photo frame hold")
        command.add_argument("--evf-frame-hold", action="store_true",
                             help="Experimental ABI 8 frame hold for EVF and rear LCD")
        command.add_argument("--burst-hpp", action="store_true", help="Independent H++ release mode")
        command.add_argument("--wifi-ap", action="store_true", help="Experimental 5 GHz camera hotspot")
        command.add_argument("--xpan-native", action="store_true",
                             help="Experimental ABI 8 photo areas: XPAN, 4:3 and DX-based 2X")
        command.add_argument("--xpan-observe", action="store_true",
                             help="With --xpan-native, log native frames and still jobs without changing them")
        command.add_argument("--burst-80ms", action="store_true",
                             help="Experimental ABI 8 pair: request 80 ms in the fastest burst row")
        command.add_argument("--release-version", help="Version embedded in the ABI 8 Z7APP.BIN")
        command.add_argument("--fx-image-area", action="store_true",
                             help="Publish 0x1C1C as FX-capable for any lens (experimental)")
        if action == "build":
            qemu = command.add_mutually_exclusive_group()
            qemu.add_argument("--with-qemu", type=Path, metavar="CHECKOUT")
            qemu.add_argument("--no-qemu", action="store_true", help="Build firmware only (default)")
            command.add_argument("--qemu-work-dir", type=Path)
            command.add_argument("--qemu-archive", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.output.exists():
            parser.error("--output must be a new directory")
        qemu_command = None
        if args.action == "build" and args.with_qemu:
            external = args.with_qemu.resolve()
            builder = external / "tools/build.py"
            if not builder.is_file() or not (external / "qemu/nikon-z7-lab.c").is_file():
                parser.error("--with-qemu requires a checkout of FenchylFeng/z7-qemu")
            qemu_command = [sys.executable, str(builder)]
            if args.qemu_work_dir:
                qemu_command += ["--work-dir", str(args.qemu_work_dir.resolve())]
            if args.qemu_archive:
                qemu_command += ["--archive", str(args.qemu_archive.resolve())]
        elif args.action == "build" and (args.qemu_work_dir or args.qemu_archive):
            parser.error("QEMU options require --with-qemu")
        eg, app, report = build_artifacts(args.source.read_bytes(), args.llvm_bin, action=args.action,
                                          jpeg_trace=args.jpeg_trace, cached_module=args.cached_module,
                                          fx_image_area=args.fx_image_area, photo_subject_af=args.photo_subject_af,
                                          release_version=args.release_version, burst_80ms=args.burst_80ms, burst_hpp=args.burst_hpp,
                                          open_gate_probe=args.open_gate_probe, xpan_native=args.xpan_native,
                                          xpan_observe=args.xpan_observe,
                                          frame_hold=args.frame_hold, evf_frame_hold=args.evf_frame_hold,
                                          wifi_ap=args.wifi_ap)
        if qemu_command:
            subprocess.run(qemu_command, cwd=external, check=True)
        args.output.mkdir(parents=True, exist_ok=False)
        if eg is not None:
            (args.output / "EG161080.BIN").write_bytes(eg)
            (args.output / "loader.main.bin").write_bytes(eg[:-2])
            if args.photo_subject_af:
                font_license = Path(__file__).resolve().parents[2] / "licenses/OFL-Noto-CJK.txt"
                shutil.copyfile(font_license, args.output / font_license.name)
        if app is not None:
            (args.output / card_loader.CARD_NAME).write_bytes(app)
            if args.photo_subject_af:
                (args.output / card_plan.TEXT_SETTINGS_NAME).write_bytes(
                    card_plan.TEXT_SETTINGS_TEMPLATE + (b"more_image_areas=0\nxpan_area=0\n" if args.xpan_native else b"xpan=0\n") +
                    (b"burst_hpp=0\n" if args.burst_hpp else b""))
            else:
                (args.output / card_plan.SETTINGS_NAME).write_bytes(card_plan.default_settings_file())
            if args.jpeg_trace or args.xpan_observe:
                (args.output / jpeg_trace_z7.FILE_NAME).write_bytes(jpeg_trace_z7.blank_log())
            if args.photo_subject_af:
                license_file = Path(__file__).resolve().parents[2] / "licenses/Z7II-Extensions-MIT.txt"
                shutil.copyfile(license_file, args.output / license_file.name)
        (args.output / "build.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if app is not None:
            print(f"{card_loader.CARD_NAME} SHA-256 {report['card_sha256']}")
        if eg is not None:
            print(f"EG161080.BIN SHA-256 {report['sha256']}")
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
