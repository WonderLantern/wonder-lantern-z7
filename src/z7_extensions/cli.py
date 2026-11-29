"""Build the signed Z7 C 3.80 card module and optional resident loader."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

from . import card_loader, card_plan
from .features.display_type_a_z7 import build as compose


def build_artifacts(source, signing_key, llvm_bin=None, *, module_only=False):
    tool_path = str(llvm_bin) if llvm_bin is not None else None
    clang, lld = (shutil.which(program, path=tool_path) for program in ("clang", "ld.lld"))
    if not clang or not lld:
        raise ValueError("Install Clang and LLD, or specify --llvm-bin")
    plan, features = compose(source, llvm_bin, af_on_af_c=True, focal_length=True,
                             playback_joystick=True, plan_class=card_plan.CardPlan)
    hooks, native_data, state_size = card_plan.layout(plan)
    content, contract = card_plan.package(plan, hooks, native_data, state_size, clang, lld)
    public_key = subprocess.check_output(["openssl", "pkey", "-in", signing_key, "-pubout"])
    modulus = card_loader.public_modulus(public_key)
    app = card_loader.sign(content, signing_key)
    report = {
        "abi": card_plan.ABI,
        "contract_sha256": contract[:32].hex(),
        "card_sha256": hashlib.sha256(app).hexdigest(),
        "card_bytes": len(app),
        "dispatch_slots": len(hooks),
        "trusted_modulus_sha256": hashlib.sha256(modulus).hexdigest(),
        "features": features,
        "camera_verified": False,
    }
    if module_only:
        return None, app, report

    eg, loader_report = card_loader.build_loader(plan.source, hooks, modulus, contract, clang, lld)
    report.update(loader_report, features=features)
    return eg, app, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    keygen = sub.add_parser("keygen", help="Generate a private signing key and a shareable public key")
    keygen.add_argument("--key", required=True, type=Path)
    keygen.add_argument("--public-key", required=True, type=Path)
    for action in ("build", "module"):
        command = sub.add_parser(action)
        command.add_argument("--source", required=True, type=Path)
        command.add_argument("--key", required=True, type=Path)
        command.add_argument("--output", required=True, type=Path, help="A new output directory")
        command.add_argument("--llvm-bin", type=Path)
        if action == "build":
            qemu = command.add_mutually_exclusive_group()
            qemu.add_argument("--with-qemu", type=Path, metavar="CHECKOUT")
            qemu.add_argument("--no-qemu", action="store_true", help="Build firmware only (default)")
            command.add_argument("--qemu-work-dir", type=Path)
            command.add_argument("--qemu-archive", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "keygen":
            card_loader.generate_key(args.key, args.public_key)
            return 0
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
        eg, app, report = build_artifacts(args.source.read_bytes(), args.key, args.llvm_bin,
                                          module_only=args.action == "module")
        if qemu_command:
            subprocess.run(qemu_command, cwd=external, check=True)
        args.output.mkdir(parents=True, exist_ok=False)
        if eg is not None:
            (args.output / "EG161080.BIN").write_bytes(eg)
            (args.output / "loader.main.bin").write_bytes(eg[:-2])
        (args.output / card_loader.CARD_NAME).write_bytes(app)
        (args.output / card_plan.SETTINGS_NAME).write_bytes(card_plan.default_settings_file())
        (args.output / "build.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"{card_loader.CARD_NAME} SHA-256 {report['card_sha256']}")
        if eg is not None:
            print(f"EG161080.BIN SHA-256 {report['sha256']}")
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
