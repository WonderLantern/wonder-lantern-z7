# Wonder Lantern Z7

[简体中文](https://github.com/WonderLantern/wonder-lantern-z7/blob/main/README.md)

This independent research fork targets the **original Nikon Z7 running C 3.80**. Supply the original `Z_7_0380.bin`. The v2.1.7-alpha build (ABI 7) produces the camera firmware `EG161080.BIN`, card module `Z7APP.BIN`, and settings file `Z7CONFIG.DAT`. [Implementation and validation](docs/SIDELOADING.md)

Another project for this camera is also available. [Nikon Z7 Extensions](https://github.com/tylermcm/nikon-z7-extensions)

**Experimental firmware can cause data loss, make the camera unresponsive, or affect Nikon warranty coverage. If you choose to use it, the author accepts no responsibility for resulting problems.** [Risk notice](RISK_NOTICE.md)

## v2.1.7-alpha (ABI 7)

This version corresponds to build `card-abi7-af-afc-fixed`. Use `EG161080.BIN` and `Z7APP.BIN` from the same build. This version stores extension settings in `Z7CONFIG.DAT` at the root of the memory card. Earlier versions used `Z7MENU.DAT`. The SHA-256 of the camera firmware `EG161080.BIN` is `4b7161157af3b61d686cfcfc83556fb7764da149febec13bcb7aa3b65f026052`.

New features

- **h WonderLantern settings** brings the extension settings together in one menu. Project Notice shows the loader ABI and the card module version.
- **h4 f2 optimization** lets you swap the main and sub-command dials and assign OK or AF candidate cycling. The standalone joystick navigation option has been removed. To use the joystick for menu navigation, go to f2 and set **Sub-selector center** to **OK** and **Sub-selector** to **Same as multi selector**.
- **h7 C1/C2** adds two resizable wide-area AF presets for still photography. Switch presets from the i menu or hold a control assigned to Focus mode/AF-area mode and turn the command dial.
- **h8 New AF detection models** adds enhanced face and eye detection and bird detection to photo a4. These use `people_twostage` from [Z7II Extensions PR #70](https://github.com/JKWTCN/z7ii-extensions/pull/70) and `bird_twostage` from v0.45.0, respectively.
- **h10 Red night mode** turns the rear LCD red, and **h11 Starlight view** brightens shadows in still photo live view. Both default to Off and can be used together.
- **Plain-text settings.** If a setting causes the camera to freeze, you can edit `Z7CONFIG.DAT` with a text editor.

Features still in progress

- **h9 5 GHz Wi-Fi (US)** defaults to Off. When enabled, it requests the US profile at the next wireless initialization. Actual 5 GHz connectivity remains unverified.
- **h12 XPAN framing 65:24** defaults to Off. The 65:24 live-view mask was confirmed on camera. JPEG and NEF files retain the native image area. Crop the image in post to get a 65:24 photo.

## v2.1 (ABI 5)

Highlights and fixes in v2.1

- **Wide-area AF detection** (`a14`). Defaults to Off. When enabled, Wide-area AF (L) follows the a4 setting for face and eye detection, face-only detection, animal detection, or Off.
- **Custom AF-ON function** (`f9`). Choose Switch AF-S to AF-C, Switch to center-point AF, or Off. With the center-point option selected in photo live view, hold AF-ON to use centered single-point AF in either AF-S or AF-C. Release AF-ON to restore the previous AF-area mode.
- **Virtual horizon and histogram.** To fix the lag seen when the updated horizon ran from the card, v2.1 moves it back into the camera firmware. The histogram now uses a compact layout similar to the Z8's.

v2.1 also includes all the features from v2.0.

- **More framing grids.** Custom Setting `d9` offers the stock 4×4 grid, 3×3, and 2×2.
- **Updated virtual horizon.** The Type A design follows the Z8 C 3.12 horizon. It hides automatically when the camera points straight up or down.
- **Histogram and horizon together.** Use DISP to switch between histogram only, both together, and horizon only. The last DISP page is restored after a cold boot; if the card module needed by the combined page is unavailable, the page before it is shown.
- **Battery percentage.** The shooting display shows the percentage inside the battery icon. The indicator turns red at 20% or below.
- **Auto ISO shortcut** (`f8`). Press the ISO button twice to toggle Auto ISO.
- **Lens focal length display.** Custom Setting `d12` supports PZ and non-PZ lenses and offers **Always display**, **Detailed view only**, and **Off**.
- **Sub-selector navigation.** Custom Setting `f10` maps the joystick to the direction buttons in MENU and photo playback. A center press acts as OK. In playback, its action follows **Playback mode** in Custom Setting `f3` (**OK button**).

The developer verified the v2.1 features on a Nikon Z7. [Implementation and validation](docs/SIDELOADING.md)

## v2.1 portable Windows tool

`Z7_FirmwarePatch_V2.1.exe` is a single-file tool for Windows x64. Double-click to run it without installing Python or LLVM. It generates the ABI 5 loader `EG161080.BIN` locally and supports each `Z7APP.BIN` version with a matching ABI contract. [Package from source](#package-the-portable-windows-tool)

1. Download the original Nikon Z7 C 3.80 firmware, `Z_7_0380.bin`. [Nikon Download Center](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)
2. Open the tool. Click **选择文件** (Choose file) and select the original firmware. Click **选择位置** (Choose folder) and select a folder that does not already contain `EG161080.BIN`.
3. Click **生成V2.1固件** (Generate V2.1 firmware), read the risk notice, and click **同意并生成固件** (Agree and generate). The tool checks the original firmware's SHA-256 and saves `EG161080.BIN` after the generated loader passes SHA-256 and CRC checks.

## Flashing steps

Flashing experimental firmware can cause data loss or permanently prevent the camera from starting. An emergency recovery procedure has yet to be verified. [Risk notice](RISK_NOTICE.md)

When upgrading from v2.0 (ABI 4), update both the camera loader and the card module. Keep your existing `Z7MENU.DAT`.

1. Confirm that the camera is an original Nikon Z7 running C 3.80 without the paid RAW video upgrade.
2. For v2.1, generate the EG `EG161080.BIN` with its portable tool and obtain the card module `Z7APP.BIN` from that GitHub Release. Download `Z7MENU.DAT` for first use.
3. Back up the camera settings and card contents. Copy `EG161080.BIN`, `Z7APP.BIN`, (and `Z7MENU.DAT` for first use) to the root of a compatible card formatted in the camera. Verify the copied firmware files' SHA-256 values and safely eject the card.
4. Insert the card while the camera is off and turn it on with a fully charged battery. **Use a Nikon lens or leave the mount empty. Remove any third-party lens or adapter before updating.** Open **Setup Menu → Firmware version → Update**. The target version stays at 3.80. Stop if **Update** is absent, the camera reports incompatibility, or the target version differs.
5. Once the update begins, maintain power and leave the card in place until the camera reports completion. Follow the on-screen instructions to turn it off, remove the card, and restart. [Nikon's stock update instructions](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)
6. After restarting, check features such as the battery percentage. Enable any features that require a menu setting.
7. If the camera shows a black screen, freezes, or fails to start during normal use, wait until any firmware write has finished. Then try removing the battery and card, reinstalling the battery, and starting without the card. If `Z7APP.BIN` is unavailable, the resident loader is designed to dispatch to stock functions. The loader remains installed.

Reference SHA-256 hashes for the v2.1 loader `EG161080.BIN` (ABI 5) and card module `Z7APP.BIN`.

| File | SHA-256 |
| --- | --- |
| `EG161080.BIN` | `1e503de4c6b87877b1330a9c8ec56bda2d6ac23191831ae2c8d83e5064b487de` |
| `Z7APP.BIN` | `b7953687db85787e57bbadd0d5ca1db1e1433b7619ba4a6ccd9ff98fc3ff91b9` |

## Build from source

### Linux and WSL

#### v2.1.7-alpha (ABI 7)

Run the command from the root of the parent workspace containing `wonder-lantern-z7/`. Place the original `Z_7_0380.bin` there. The command uses the workspace's existing Conda environment at `.linux-build/nikon`. It requires Python 3.12, Clang, LLD, Git, NumPy, Pillow, Unicorn, and the project's Python dependencies.

The build also requires these local files and source trees.

- `scripts/`, `wonder-lantern-z30/`, and `work/z7-type-a-public/z7-firmware-extensions/src/` provide the photo AF and font tools.
- The Git history in `repos/z7ii-extensions/` must include the PR #70 merge commit `46a6929`. The build extracts the models and weights from that commit.
- `work/z8-c312-type-a/modules/eg2070_031200.bi.payload.bin` supplies the Z8 C 3.12 focus area size table.
- `C1-C2-ref/ref1.jpg` and `C1-C2-ref/ref2.jpg` supply the icons for resizing the focus area. The build checks the SHA-256 of both original images.

Choose a directory that does not yet exist for `--output`. Use a new name for each build.

```bash
PYTHONPATH=wonder-lantern-z7/src bash scripts/with_nikon_env.sh python -m z7_extensions build \
  --source Z_7_0380.bin --llvm-bin .linux-build/nikon/bin \
  --photo-subject-af --release-version v2.1.7-alpha \
  --output wonder-lantern-z7/.private/build/card-abi7-alpha
```

The output directory contains the matching `EG161080.BIN` and `Z7APP.BIN`, the initial `Z7CONFIG.DAT`, `loader.main.bin` for QEMU, license files, and `build.json`. Verify the camera firmware against `sha256` and the card module against `card_sha256` in the manifest. [ABI 7 build and validation](docs/SIDELOADING.md#abi-7-照片对象侦测与-c1c2)

#### v2.1 (ABI 5)

Run these commands from the root of the `wonder-lantern-z7/` repository. Install Python 3.10+, Clang, and LLD. Use Python 3.12+ when building QEMU as well.

```bash
python -m pip install .
z7-extensions build --source /path/to/Z_7_0380.bin \
  --output .private/build/card-abi5 --no-qemu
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

Outputs go to `.private/builds/abi5-<timestamp>/` by default. Use `-BuildDirectory` to choose a new directory. It contains `EG161080.BIN`, `loader.main.bin` for QEMU, the card module `Z7APP.BIN`, the initial settings file `Z7MENU.DAT`, and `build.json`. The script verifies the on-disk loader, MAIN image, and card module against the manifest's SHA-256 values.

To build QEMU as well, pass the separate checkout with `-QemuCheckout`. Use `-QemuWorkDirectory` and `-QemuArchive` to reuse an existing build directory and source archive. [Separate QEMU repository](https://github.com/FenchylFeng/z7-qemu)

#### Package the portable Windows tool

Prepare the Windows build environment above. The packager builds the loader from the original firmware and source code, checks the v2.1 reference SHA-256 by default, and embeds the loader patch and verification data. Users supply the original firmware at runtime.

```powershell
.\.private\venv-windows\Scripts\python.exe -m pip install 'PyInstaller==6.22.3'
.\.private\venv-windows\Scripts\python.exe tools/package_windows.py --source 'C:\path\to\Z_7_0380.bin'
```

The default output is `.private/dist/abi5/Z7_FirmwarePatch_V2.1.exe`. Use `--llvm-bin` to select the LLVM directory and `--output` to select a new output directory. When packaging a local build, pass the loader's `sha256` from its `build.json` with `--expected-sha256`.

## Card and activation

Copy `Z7APP.BIN` and `Z7MENU.DAT` to the card root for first use. After a cold boot, the original shooting display's first battery icon draw triggers loading. If the card is unavailable, later draws can retry, up to eight attempts in total and at least 500 ms apart. Opening d9 also triggers an attempt. A module that passes integrity and compatibility checks stays in RAM for the session. Cold boot after swapping the card or module. If the card or module is missing, or checks fail, the Type A horizon remains available and the card features fall back to stock behavior.

The card's `Z7MENU.DAT` stores choices for a14, the d9 grid, d12 focal length, and f8–f10. Choices confirmed in the menu are saved and restored at the next automatic load. A new card starts with the camera's current grid, a14 and the shortcuts off, and focal length shown in all shooting views. Keep the existing settings file when updating. Missing or corrupt settings use defaults, and you can still adjust them for the current session.

The Z7 C 3.80 supports compatible XQD and CFexpress Type B cards. Both use the same module file, which the loader reads through the stock API at `A:\Z7APP.BIN`. Compatibility across card types and waking from standby require separate verification. Nikon requires an XQD card for stock updates starting from C 2.10 or earlier. [Nikon C 3.80 download instructions](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[简体中文](README.md) · [Credits and licenses](THIRD_PARTY_NOTICES.md)
