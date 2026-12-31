# Wonder Lantern Z7 v2.2

[简体中文](README.md)

This independent research fork targets the **original Nikon Z7 running C 3.80**. Supply the original `Z_7_0380.bin`. The v2.2 build (ABI 8) produces the camera firmware `EG161080.BIN`, card module `Z7APP.BIN`, and settings file `Z7CONFIG.DAT`. [Implementation and validation](docs/SIDELOADING.md)

Another project for this camera is also available. [Nikon Z7 Extensions](https://github.com/tylermcm/nikon-z7-extensions)

**Experimental firmware can cause data loss, make the camera unresponsive, or affect Nikon warranty coverage. If you choose to use it, the author accepts no responsibility for resulting problems.** [Risk notice](RISK_NOTICE.md)

Every version has worked normally on my Z7 so far, but two testers reported **serious problems** with earlier versions. One experienced focusing problems after updating with a Nikon Z 24–200 mm lens attached. The other reported intermittent black screens and shutter errors on v2.1.7-alpha. It is still unclear whether the custom firmware caused these problems or which changes may have contributed. v2.2 fixes several issues in v2.1.7-alpha that could cause black screens. These fixes may cover only some cases. Please assess the risk for yourself.

- If your camera fails to start immediately after flashing, contact me directly. The camera needs SAPP recovery or repair. SAPP recovery for the Z7 is still in development.
- If the camera starts after flashing but problems occur during use, turn it off and remove the card and battery. Reinsert the battery, start the camera without the card, turn off `h0` in Custom Settings, and then reinsert the card. This disables the custom firmware's extensions.

## Features and settings

Use the firmware and card module from the same ABI 8 build. Open **Custom Settings → h WonderLantern settings → Project Notice** to check the loader ABI and card module version. The full menu appears after the module loads.

- **h0 Enable WonderLantern extensions** defaults to Off. It works without a card. On tries to load the module immediately. Off blocks new loads and disables running extensions on the next cold start.
- **h1 Framing grid** selects 4×4, 3×3, 2×2 or Off. Enable d9 to display the grid.
- **h2 Focal length** displays the focal length on all shooting pages, on the detailed page only, or hides it.
- **h3 ISO double-click** toggles Auto ISO with two short presses of the ISO button.
- **h4 f2 optimization** lets you swap the main and sub-command dials and assign OK or AF candidate cycling. To use the joystick for menu navigation, go to f2 and set **Sub-selector center** to **OK** and **Sub-selector** to **Same as multi selector**.
- **h5 Custom AF-ON** lets you hold AF-ON in still photo live view to switch from AF-S to AF-C or temporarily select the center single point. Release the button to restore the previous setting.
- **h6 Wide-area AF detection** applies the photo a4 detection setting to Wide-area AF (L, C1 and C2).
- **h7 Custom-area AF (C1/C2)** adds two resizable wide-area AF presets for still photography. In the i menu, highlight C1 or C2 and hold OK for about half a second to resize the area. Press left or right to adjust the width and up or down to adjust the height, then press OK to save. You can also resize the area in live view by holding down the movie-record button and moving the sub-selector.
- **h8 New AF detection models** adds enhanced face and eye detection and bird detection to photo a4. These use `people_twostage` from [Z7II Extensions PR #70](https://github.com/JKWTCN/z7ii-extensions/pull/70) and `bird_twostage` from v0.45.0, respectively.
- **h9 5GHz Wi-Fi (US)** enables 5 GHz both when the camera joins an existing Wi-Fi network and when it starts its own hotspot. In tests with ZRelay, photo transfers reached about 2 MB/s over 2.4 GHz and 3 MB/s over 5 GHz.
- **h10 Red night mode** turns the rear LCD red, and **h11 Starlight view** brightens still photo live view by +2 EV. Both default to Off and can be used together.
- **h12 XPAN 65:24 framing** masks the top and bottom of live view on both the rear LCD and the viewfinder. Photos retain the camera's native image area.
- **h13 High-speed continuous H++** adds a 12.5 fps release mode when enabled. It automatically uses 12-bit RAW when saving RAW and restores the previous bit depth when you switch to another release mode.

Press **DISP** to cycle through shooting displays, including the compact histogram, the combined histogram and Type A virtual horizon, and the standalone horizon. The rear screen shows the battery percentage on supported shooting pages.

## Flashing steps

Flashing experimental firmware can cause data loss or permanently prevent the camera from starting. An emergency recovery procedure has yet to be verified. A SAPP recovery tool is planned. [Risk notice](RISK_NOTICE.md)

1. Confirm that the camera is an original Nikon Z7 running C 3.80 without the paid RAW video upgrade.
2. Prepare the matching v2.2 `EG161080.BIN` and `Z7APP.BIN`. For first use, also prepare the supplied `Z7CONFIG.DAT`. On Windows x64, run `Z7_FirmwarePatch_V2.2.exe`, select the original `Z_7_0380.bin` and an empty folder, then review the risk notice and confirm. The tool generates only `EG161080.BIN`. Use the card module and initial settings file from the matching v2.2 build.
3. Back up camera settings and card contents. Copy the three files to the root of a compatible card formatted in the camera. You can keep your existing `Z7CONFIG.DAT` when updating. Check the firmware and module hashes against the table below and safely eject the card.
4. Insert the card while the camera is off and turn it on with a fully charged battery. **Use a Nikon lens or leave the mount empty. Remove any third-party lens or adapter before updating.** Open **Setup Menu → Firmware version → Update**. The target version stays at 3.80. Stop if **Update** is absent, the camera reports incompatibility, or the target version differs.
5. Once the update begins, maintain power and leave the card in place until the camera reports completion. Follow the on-screen instructions to turn it off, remove the card, and restart. [Nikon's stock update instructions](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)
6. After restarting, enable h0 if present and reopen the h menu. Open **h WonderLantern settings → Project Notice** and check for ABI 8 and v2.2.
7. If the camera shows a black screen, freezes, or fails to start during normal use, wait until any firmware write has finished. Then try removing the battery and card, reinstalling the battery, and starting without the card. If `Z7APP.BIN` is unavailable, the resident loader is designed to dispatch to stock functions. The loader remains installed.

## v2.2 SHA-256 checksums

| File | SHA-256 |
| --- | --- |
| `EG161080.BIN` | `90220e9faf1b36a6fb09600ec4cbdac68fd765e7572526ed1a7edb7dfdf7c16c` |
| `Z7APP.BIN` | `a463af1d5919ef4df56ab5c7b42677c1bb57feaa1bf1f412460524000e586ec3` |
| `Z7CONFIG.DAT` | `e8ef7d0ad39f0081bb1c69362269f099e7b0587162cc97d62cdb92a5bd8e21e8` |

The configuration `Z7CONFIG.DAT` hash applies to the initial file. The camera rewrites it when you save settings.

## Build from source

### Linux and WSL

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
  --photo-subject-af --release-version v2.2 --evf-frame-hold --burst-hpp --wifi-ap \
  --output wonder-lantern-z7/.private/build/v2.2
```

The output directory contains the matching `EG161080.BIN` and `Z7APP.BIN`, the initial `Z7CONFIG.DAT`, `loader.main.bin` for QEMU, license files, and `build.json`. Verify the camera firmware against `sha256` and the card module against `card_sha256` in the manifest. The `contract_id` starts with `574c5a37` (ASCII `WLZ7`). [ABI 8 build and validation](docs/SIDELOADING.md#v22-abi-8-配对)

### Native Windows x64 build

Open PowerShell in the parent workspace root with the local inputs listed above. The build also needs `repos/z72-qemu-main/analyze/`, `repos/z7ii-extensions/extensions/plugins/custom_wide_af/icons.h`, and three files in the repository's `src/z7_extensions/features/firmware_menu_badges/` directory. These are `a4-eye-plus.png`, `a4-bird.png`, and `f2-candidates.png`.

The verified Windows build used Git, LLVM 23.1.5 (Clang and LLD), Anaconda Python 3.11.5 and Pillow 10.0.1 with zlib 1.2.13. Check the compression library using the first command below. With zlib-ng, the icons have identical pixels, but the compressed sizes change the card module layout and SHA-256.

```powershell
python -c "from PIL import Image, features; print(Image.__version__, features.version('zlib'))"
python -m pip install keystone-engine==0.9.2 capstone==5.0.7 unicorn==2.1.4 numpy==2.4.6
$env:PYTHONPATH = 'wonder-lantern-z7/src'
$llvm = 'C:\path\to\llvm-mingw\bin'
python -X utf8 -m z7_extensions build `
  --source Z_7_0380.bin --llvm-bin $llvm `
  --photo-subject-af --release-version v2.2 --evf-frame-hold --burst-hpp --wifi-ap `
  --output wonder-lantern-z7/.private/build/v2.2-windows
$build = 'wonder-lantern-z7/.private/build/v2.2-windows'
Get-FileHash "$build/EG161080.BIN", "$build/Z7APP.BIN", "$build/Z7CONFIG.DAT"
```

Set `$llvm` to the directory containing `clang.exe` and `ld.lld.exe`. Compare all three SHA-256 hashes with the table above before packaging.

### Package the v2.2 portable Windows tool

From the `wonder-lantern-z7/` repository root, use Python 3.12 x64 with Tk. The packager identifies v2.2 (ABI 8) from `build.json`, checks the loader's SHA-256 and CRC, and embeds the patch, version information and licenses in a single EXE. Running the EXE requires no Python installation.

```powershell
python -m pip install 'PyInstaller==6.22.3'
$env:PYTHONPATH = 'src'
python tools/package_windows.py --source ../Z_7_0380.bin --build-dir .private/build/v2.2-windows
```

The default output is `.private/dist/abi8/Z7_FirmwarePatch_V2.2.exe`. Use `--output` to select a new directory for another run. For a custom build, pass the loader hash from `build.json` with `--expected-sha256`. For the archived v2.1.7-alpha (ABI 7) build, set `--build-dir` to `.private/build/v2.1.7-alpha`. Its default output directory is `.private/dist/abi7/`.

## Card and activation

Make sure h0 is enabled. After a cold start, the camera first attempts to load `Z7APP.BIN` when it draws the rear-screen battery icon. It tries up to 32 times at intervals of at least 500 ms. Opening category h in Custom Settings also triggers a retry. If the module is unavailable, Project Notice shows **未加载Z7APP.BIN** and shooting uses the stock functions. Power the camera off and on to load the module after replacing the card or module.

With the camera off, edit `Z7CONFIG.DAT` in the card root using a text editor. Use one `key=value` per line in ASCII or UTF-8. If the file is missing, settings apply only to the current session. [Settings and defaults](docs/Z7CONFIG.md)

The Z7 C 3.80 supports compatible XQD and CFexpress Type B cards. Both use the same module file, which the loader reads through the stock API at `A:\Z7APP.BIN`. Compatibility across card types and waking from standby require separate verification. Nikon requires an XQD card for stock updates starting from C 2.10 or earlier. [Nikon C 3.80 download instructions](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[简体中文](README.md) · [Credits and licenses](THIRD_PARTY_NOTICES.md)
