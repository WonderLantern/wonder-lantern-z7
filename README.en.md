# Wonder Lantern Z7

This independent research fork targets the **original Nikon Z7 running C 3.80** and uses the card-based approach shared by other WonderLantern projects. Supply the original `Z_7_0380.bin`. The build produces the resident loader `EG161080.BIN`, card module `Z7APP.BIN`, and settings file `Z7MENU.DAT`. The card module contains the feature logic, graphics, menu resources, and input mappings. The camera's MAIN image handles loading, compatibility and integrity checks, dispatch, and fallback to stock behavior. [Implementation and validation](docs/SIDELOADING.md)

Another project for this camera is also available. [Nikon Z7 Extensions](https://github.com/tylermcm/nikon-z7-extensions)

**Experimental firmware can cause data loss, make the camera unresponsive, or affect Nikon warranty coverage. If you choose to use it, the author accepts no responsibility for resulting problems.** [Risk notice](RISK_NOTICE.md)

## Current version · v2.0

V2.0 provides the same features as V1.6 through a card module. V1.6 implemented them directly in the firmware.

- **More framing grids.** Custom Setting `d9` offers the stock 4×4 grid, 3×3, and 2×2.
- **Updated virtual horizon.** The Type A design follows the Z8 C 3.12 horizon. It hides automatically when the camera points straight up or down.
- **Histogram and horizon together.** Use DISP to switch between histogram only, both together, and horizon only.
- **Battery percentage.** The shooting display shows the percentage inside the battery icon. The indicator turns red at 20% or below.
- **Auto ISO shortcut.** Enable Custom Setting `f8` to toggle Auto ISO by pressing ISO twice. The stock ISO button and front command dial also toggle Auto ISO.
- **Back-button AF-C.** Enable Custom Setting `f9` to focus continuously with AF-ON while the camera is set to AF-S.
- **Lens focal length display.** Custom Setting `d12` supports PZ and non-PZ lenses and offers **Always display**, **Detailed view only**, and **Off**.
- **Sub-selector navigation.** Custom Setting `f10` maps the joystick to the direction buttons in MENU and photo playback. A center press acts as OK. In playback, its action follows **Playback mode** in Custom Setting `f3` (**OK button**).

The developer verified the features in V2.0 and V1.6 builds on a Nikon Z7. [Implementation and validation](docs/SIDELOADING.md)

## Portable Windows tool

`Z7_FirmwarePatch_V2.0.exe` is a single-file tool for Windows x64. Double-click to run it without installing Python or LLVM. It generates the resident loader `EG161080.BIN` locally and supports each `Z7APP.BIN` version with a matching ABI contract. [Package from source](#package-the-portable-windows-tool)

1. Download the original Nikon Z7 C 3.80 firmware, `Z_7_0380.bin`. [Nikon Download Center](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)
2. Open the tool. Click **选择文件** (Choose file) and select the original firmware. Click **选择位置** (Choose folder) and select a folder that does not already contain `EG161080.BIN`.
3. Click **生成V2.0固件** (Generate V2.0 firmware), read the risk notice, and click **同意并生成固件** (Agree and generate). The tool checks the original firmware's SHA-256 and saves `EG161080.BIN` after the generated loader passes SHA-256 and CRC checks.

## Flashing steps

Flashing experimental firmware can cause data loss or permanently prevent the camera from starting. An emergency recovery procedure has yet to be verified. [Risk notice](RISK_NOTICE.md)

1. Confirm that the camera is an original Nikon Z7 running C 3.80 without the paid RAW video upgrade.
2. Generate `EG161080.BIN` with the portable tool and obtain a `Z7APP.BIN` with a matching ABI contract from GitHub Releases. Prepare `Z7MENU.DAT` for first use. Check a release loader against the SHA-256 below and local builds against `build.json`.
3. Back up the camera settings and card contents. Copy `EG161080.BIN`, `Z7APP.BIN`, and `Z7MENU.DAT` to the root of a compatible card formatted in the camera. Verify the copied firmware files' SHA-256 values and safely eject the card.
4. Insert the card while the camera is off and turn it on with a fully charged battery. **Use a Nikon lens or leave the mount empty. Remove any third-party lens or adapter before updating.** Open **Setup Menu → Firmware version → Update**. The target version stays at C 3.80. Stop if **Update** is absent, the camera reports incompatibility, or the target version differs.
5. Once the update begins, maintain power and leave the card in place until the camera reports completion. Follow the on-screen instructions to turn it off, remove the card, and restart. [Nikon's stock update instructions](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)
6. After restarting, check features such as the battery percentage. Enable any features that require a menu setting.
7. If the camera shows a black screen, freezes, or fails to start during normal use, wait until any firmware write has finished. Then try removing the battery and card, reinstalling the battery, and starting without the card. If `Z7APP.BIN` is unavailable, the resident loader is designed to dispatch to stock functions. The loader remains installed.

The V2.0 ABI 4 loader `EG161080.BIN` has the following reference SHA-256.

```text
a85db4615eb5c460d495b5612eeb39ae1b4511e410a91b8bd6b2c2a80f361606
```

## Build from source

### Linux and WSL

Install Python 3.10+, Clang, and LLD. Use Python 3.12+ when building QEMU as well. Run these commands from the repository root.

```bash
python -m pip install .
z7-extensions build --source /path/to/Z_7_0380.bin \
  --output .private/build/card-v20 --no-qemu
```

You can use `python patch.py` in place of `z7-extensions`. Use `--llvm-bin /path/to/llvm/bin` when Clang and LLD are outside PATH. Outputs include the experimental EG loader, `loader.main.bin` for QEMU, the card module, initial settings file, and `build.json` with hashes.

Firmware-only builds are the default. To build QEMU as well, clone the separate QEMU repository and replace `--no-qemu` with `--with-qemu /path/to/z7-qemu`. Use `--qemu-work-dir` and `--qemu-archive` to reuse an external build directory and source archive. [Separate QEMU repository](https://github.com/FenchylFeng/z7-qemu)

To prepare a module release, run `z7-extensions module --source /path/to/Z_7_0380.bin --output .private/build/module-release`. Attach `Z7APP.BIN` to the release and include the `contract_sha256` and `card_sha256` from `build.json` in the release notes. You can also attach the initial `Z7MENU.DAT` for first-time installs. Use the `loader` subcommand to build the loader on its own.

### Windows

Use PowerShell on 64-bit Windows with Python 3.12 or later, Clang, and LLD. Download the original `Z_7_0380.bin` and run this command from the repository root. [Nikon Download Center](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

```powershell
.\Setup-Z7.ps1 -SourceFirmware 'C:\path\to\Z_7_0380.bin'
```

The script creates a virtual environment in `.private/venv-windows/` and installs the dependencies. Use `-PythonPath` to choose the interpreter for a new environment or `-LlvmBin` to select the directory containing Clang and LLD.

Outputs go to `.private/builds/v2.0-<timestamp>/` by default. Use `-BuildDirectory` to choose a new directory. It contains `EG161080.BIN`, `loader.main.bin` for QEMU, the card module `Z7APP.BIN`, the initial settings file `Z7MENU.DAT`, and `build.json`. The script verifies the on-disk loader, MAIN image, and card module against the manifest's SHA-256 values.

To build QEMU as well, pass the separate checkout with `-QemuCheckout`. Use `-QemuWorkDirectory` and `-QemuArchive` to reuse an existing build directory and source archive. [Separate QEMU repository](https://github.com/FenchylFeng/z7-qemu)

#### Package the portable Windows tool

Prepare the Windows build environment above. The packager builds the loader from the original firmware and source code, checks the reference hash, and embeds the loader patch and verification data. Users supply the original firmware at runtime.

```powershell
.\.private\venv-windows\Scripts\python.exe -m pip install 'PyInstaller==6.22.3'
.\.private\venv-windows\Scripts\python.exe tools/package_windows.py --source 'C:\path\to\Z_7_0380.bin'
```

The default output is `.private/dist/v2.0/Z7_FirmwarePatch_V2.0.exe`. Use `--llvm-bin` to select the LLVM directory and `--output` to select a new output directory. To package a local build, pass its `build.json` value for `sha256` with `--expected-sha256`.

## Card and activation

Copy `Z7APP.BIN` and `Z7MENU.DAT` to the card root for first use. After a cold boot, the original shooting display's first battery icon draw triggers loading. If the card is unavailable, later draws can retry, up to eight attempts in total and at least 500 ms apart. Opening d9 also triggers an attempt. A module that passes integrity and compatibility checks stays in RAM for the session. Cold boot after swapping the card or module. If the card or module is missing, or checks fail, the loader dispatches to stock functions.

The card's `Z7MENU.DAT` stores choices for the d9 grid, d12 focal length, and f8–f10. Choices confirmed in the menu are saved and restored at the next automatic load. A new card starts with the camera's current grid, shortcuts off, and focal length shown in all shooting views. Keep the existing settings file when updating. Missing or corrupt settings use defaults, and you can still adjust them for the current session.

The Z7 C 3.80 supports compatible XQD and CFexpress Type B cards. Both use the same module file, which the loader reads through the stock API at `A:\Z7APP.BIN`. Compatibility across card types and waking from standby require separate verification. Nikon requires an XQD card for stock updates starting from C 2.10 or earlier. [Nikon C 3.80 download instructions](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[简体中文](README.md) · [Credits and licenses](THIRD_PARTY_NOTICES.md)
