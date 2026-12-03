"""Package the V2.1 (ABI 5) loader generator as a Windows x64 executable."""

import argparse
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from windows_loader_delta import make_delta
from z7_extensions.cli import build_artifacts
from z7_extensions.container import extract_eg


ROOT = Path(__file__).resolve().parents[1]
NAME = "Z7_FirmwarePatch_V2.1"
LOADER_SHA256 = "1e503de4c6b87877b1330a9c8ec56bda2d6ac23191831ae2c8d83e5064b487de"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--llvm-bin", type=Path, help="Directory containing Clang and LLD")
    parser.add_argument("--expected-sha256", default=LOADER_SHA256,
                        help="Expected loader fingerprint for this build")
    parser.add_argument("--output", type=Path, default=ROOT / ".private/dist/abi5")
    args = parser.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"} or sys.maxsize <= 2**32:
        parser.error("Packaging requires x64 Python on Windows")
    output = args.output.resolve()
    if output.exists():
        parser.error("--output must be a new directory")
    try:
        source = args.source.read_bytes()
        loader, _, _ = build_artifacts(source, args.llvm_bin, action="loader")
        delta = make_delta(extract_eg(source), loader, args.expected_sha256.lower())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))

    private = ROOT / ".private"
    private.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="package-z7-", dir=private) as temporary:
        work = Path(temporary)
        asset = work / "loader-delta.json"
        asset.write_text(json.dumps(delta), encoding="utf-8")
        licenses = work / "licenses"
        shutil.copytree(ROOT / "licenses", licenses)
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            shutil.copyfile(ROOT / name, licenses / name)
        pyinstaller = distribution("PyInstaller")
        for file in pyinstaller.files or ():
            if file.name.lower() in {"license.txt", "copying.txt"}:
                shutil.copyfile(pyinstaller.locate_file(file), licenses / f"PyInstaller-{file.name}")
        python = Path(sys.base_prefix)
        for file in (python / "LICENSE.txt", python / "tcl/tk8.6/license.terms"):
            if file.is_file():
                shutil.copyfile(file, licenses / file.name)
        env = dict(os.environ, PYINSTALLER_CONFIG_DIR=str(work / "cache"))
        for variable, name in (("TCL_LIBRARY", "tcl8.6"), ("TK_LIBRARY", "tk8.6")):
            path = python / "tcl" / name
            if path.is_dir():
                env.setdefault(variable, path.as_posix())
        # PyInstaller may silently omit Tk when Tcl cannot initialize.
        subprocess.run([sys.executable, "-c", "import tkinter; tkinter.Tcl()"], env=env, check=True)
        subprocess.run([
            sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noupx",
            "--name", NAME, "--distpath", str(output), "--workpath", str(work / "build"),
            "--specpath", str(work), "--paths", str(ROOT / "src"),
            "--add-data", f"{asset}:.", "--add-data", f"{licenses}:licenses",
            "--add-data", f"{ROOT / 'src/z7_extensions/platform/z7_380_zero_samples.json'}:z7_extensions/platform",
            str(ROOT / "tools/windows_firmware_patch.py"),
        ], cwd=ROOT, env=env, check=True)
    print(output / f"{NAME}.exe")


if __name__ == "__main__":
    main()
