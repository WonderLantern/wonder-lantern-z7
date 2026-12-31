"""Package a supported Z7 loader generator as a Windows x64 executable."""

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
from z7_extensions.container import extract_eg


ROOT = Path(__file__).resolve().parents[1]
RELEASES = {
    ("v2.2", 8): "90220e9faf1b36a6fb09600ec4cbdac68fd765e7572526ed1a7edb7dfdf7c16c",
    ("v2.1.7-alpha", 7): "4b7161157af3b61d686cfcfc83556fb7764da149febec13bcb7aa3b65f026052",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--build-dir", type=Path, required=True,
                        help="Directory containing build.json and EG161080.BIN")
    parser.add_argument("--expected-sha256",
                        help="Expected loader fingerprint for this build")
    parser.add_argument("--output", type=Path, help="New directory (default: .private/dist/abiN)")
    args = parser.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"} or sys.maxsize <= 2**32:
        parser.error("Packaging requires x64 Python on Windows")
    try:
        manifest = json.loads((args.build_dir / "build.json").read_bytes())
        version, abi = manifest.get("release_version"), manifest.get("abi")
        if (version, abi) not in RELEASES:
            raise ValueError("Expected a v2.2 ABI 8 or v2.1.7-alpha ABI 7 build.")
        output = (args.output or ROOT / f".private/dist/abi{abi}").resolve()
        if output.exists():
            parser.error("--output must be a new directory")
        executable_name = f"Z7_FirmwarePatch_V{version[1:]}"
        expected = (args.expected_sha256 or RELEASES[version, abi]).lower()
        if manifest.get("sha256") != expected:
            raise ValueError("The build manifest does not match the expected loader SHA-256.")
        loader = (args.build_dir / "EG161080.BIN").read_bytes()
        delta = make_delta(extract_eg(args.source.read_bytes()), loader, expected)
        delta.update(release_version=version, abi=abi)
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
            "--name", executable_name, "--distpath", str(output), "--workpath", str(work / "build"),
            "--specpath", str(work), "--paths", str(ROOT / "src"),
            "--add-data", f"{asset}:.", "--add-data", f"{licenses}:licenses",
            "--add-data", f"{ROOT / 'src/z7_extensions/platform/z7_380_zero_samples.json'}:z7_extensions/platform",
            str(ROOT / "tools/windows_firmware_patch.py"),
        ], cwd=ROOT, env=env, check=True)
    print(output / f"{executable_name}.exe")


if __name__ == "__main__":
    main()
