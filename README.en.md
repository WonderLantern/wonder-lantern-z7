# Wonder Lantern Z7 v2.1.7-alpha

[简体中文](README.md) · [Previous release](docs/README.v2.1.en.md)

This independent research fork targets the **original Nikon Z7 running C 3.80**. Supply the original `Z_7_0380.bin`. The v2.1.7-alpha build (ABI 7) produces the camera firmware `EG161080.BIN`, card module `Z7APP.BIN`, and settings file `Z7CONFIG.DAT`. [Implementation and validation](docs/SIDELOADING.md)

Another project for this camera is also available. [Nikon Z7 Extensions](https://github.com/tylermcm/nikon-z7-extensions)

**Experimental firmware can cause data loss, make the camera unresponsive, or affect Nikon warranty coverage. If you choose to use it, the author accepts no responsibility for resulting problems.** [Risk notice](RISK_NOTICE.md)

## Features and settings

Use the firmware and card module from the same ABI 7 build. Open **Custom Settings → h WonderLantern settings → Project Notice** to check the loader ABI and card module version. The full menu appears after the module loads.

- **h1 Framing grid** selects 4×4, 3×3, 2×2 or Off. Enable d9 to display the grid.
- **h2 Focal length** displays the focal length on all shooting pages, on the detailed page only, or hides it.
- **h3 ISO double-click** toggles Auto ISO with two short presses of the ISO button.
- **h4 f2 optimization** lets you swap the main and sub-command dials and assign OK or AF candidate cycling. To use the joystick for menu navigation, go to f2 and set **Sub-selector center** to **OK** and **Sub-selector** to **Same as multi selector**.
- **h5 Custom AF-ON** lets you hold AF-ON in still photo live view to switch from AF-S to AF-C or temporarily select the center single point. Release the button to restore the previous setting.
- **h6 Wide-area AF detection** applies the photo a4 detection setting to Wide-area AF (L, C1 and C2).
- **h7 C1/C2** adds two resizable wide-area AF presets for still photography. In the i menu, highlight C1 or C2 and hold OK for about half a second to resize the area. Press left or right to adjust the width and up or down to adjust the height, then press OK to save. You can also resize the area in live view by holding down the movie-record button and moving the sub-selector.
- **h8 New AF detection models** adds enhanced face and eye detection and bird detection to photo a4. These use `people_twostage` from [Z7II Extensions PR #70](https://github.com/JKWTCN/z7ii-extensions/pull/70) and `bird_twostage` from v0.45.0, respectively.
- **h9 5 GHz Wi-Fi** defaults to Off. Enable it only in the US. It requests the US profile at the next wireless initialization. Actual 5 GHz connectivity remains unverified.
- **h10 Red night mode** turns the rear LCD red, and **h11 Starlight view** brightens shadows in still photo live view. Both default to Off and can be used together.
- **h12 XPAN framing** defaults to Off. The 65:24 live-view mask was confirmed on camera. JPEG and NEF files retain the native image area. Crop the image in post to get a 65:24 photo.

Press **DISP** to cycle through shooting displays, including the compact histogram, the combined histogram and Type A virtual horizon, and the standalone horizon. The rear screen shows the battery percentage on supported shooting pages.

## Portable Windows tool

Double-click the Windows x64 executable `Z7_FirmwarePatch_V2.1.7-alpha.exe` to generate the ABI 7 loader locally. Python and LLVM are unnecessary at runtime. Use the matching card module and configuration from the same build.

1. Download the original Nikon Z7 C 3.80 firmware, `Z_7_0380.bin`. [Nikon Download Center](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)
2. Open the tool. Click **选择文件** (Choose file) and select the original firmware. Click **选择位置** (Choose folder) and select a folder that does not already contain `EG161080.BIN`.
3. Click **生成v2.1.7-alpha固件** (Generate v2.1.7-alpha firmware), read the risk notice, and click **同意并生成固件** (Agree and generate). The tool checks the original firmware's SHA-256 and saves `EG161080.BIN` after the generated loader passes SHA-256 and CRC checks.

## Flashing steps

Flashing experimental firmware can cause data loss or permanently prevent the camera from starting. An emergency recovery procedure has yet to be verified. [Risk notice](RISK_NOTICE.md)

1. Confirm that the camera is an original Nikon Z7 running C 3.80 without the paid RAW video upgrade.
2. Generate `EG161080.BIN` with the portable tool or use the source build. Prepare the matching `Z7APP.BIN` and, for first use, the supplied `Z7CONFIG.DAT`.
3. Back up camera settings and card contents. Copy the three files to the root of a compatible card formatted in the camera. Keep an existing ABI 7 configuration when updating. Check the firmware and module hashes against the table below and safely eject the card.
4. Insert the card while the camera is off and turn it on with a fully charged battery. **Use a Nikon lens or leave the mount empty. Remove any third-party lens or adapter before updating.** Open **Setup Menu → Firmware version → Update**. The target version stays at 3.80. Stop if **Update** is absent, the camera reports incompatibility, or the target version differs.
5. Once the update begins, maintain power and leave the card in place until the camera reports completion. Follow the on-screen instructions to turn it off, remove the card, and restart. [Nikon's stock update instructions](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)
6. After restarting, open **h WonderLantern settings → Project Notice** and check for ABI 7 and v2.1.7-alpha.
7. If the camera shows a black screen, freezes, or fails to start during normal use, wait until any firmware write has finished. Then try removing the battery and card, reinstalling the battery, and starting without the card. If `Z7APP.BIN` is unavailable, the resident loader is designed to dispatch to stock functions. The loader remains installed.

## v2.1.7-alpha SHA-256 checksums

| File | SHA-256 |
| --- | --- |
| `EG161080.BIN` | `4b7161157af3b61d686cfcfc83556fb7764da149febec13bcb7aa3b65f026052` |
| `Z7APP.BIN` | `50ebc4e276106d07b89b2e4f4d9ca8b09ad2f3e083c0d37d793f990b642b7e34` |
| `Z7CONFIG.DAT` | `c0335613a2c3f672b1552975bb8d3a9ff0d4be7383c991a6eacfcd30c9e0a5f5` |
| `Z7_FirmwarePatch_V2.1.7-alpha.exe` | `868d6b2ae0c643ac89d64255fd9e66ca64ddc3913884c7d6f6cebd41ef8c2789` |

The configuration hash applies to the initial file. The camera rewrites it when you save settings. A local rebuild of the executable may have a different hash.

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
  --photo-subject-af --release-version v2.1.7-alpha \
  --output wonder-lantern-z7/.private/build/v2.1.7-alpha
```

The output directory contains the matching `EG161080.BIN` and `Z7APP.BIN`, the initial `Z7CONFIG.DAT`, `loader.main.bin` for QEMU, license files, and `build.json`. Verify the camera firmware against `sha256` and the card module against `card_sha256` in the manifest. [ABI 7 build and validation](docs/SIDELOADING.md#abi-7-照片对象侦测与-c1c2)

### Package the portable Windows tool

On Windows x64, put the Linux or WSL build output in `.private/build/v2.1.7-alpha`. From the repository root, run the following in PowerShell with Python 3.12 and Tk. The packager verifies the build manifest and loader hash, then embeds the patch and verification data.

```powershell
python -m pip install 'PyInstaller==6.22.3'
$env:PYTHONPATH = 'src'
python tools/package_windows.py --source 'C:\path\to\Z_7_0380.bin' --build-dir .private/build/v2.1.7-alpha
```

The default output is `.private/dist/abi7/Z7_FirmwarePatch_V2.1.7-alpha.exe`. Use `--output` to select a new directory. For a custom build, pass the loader hash from `build.json` with `--expected-sha256`.

## Card and activation

After a cold start, the rear-screen battery icon triggers loading of `Z7APP.BIN`. The camera tries up to 32 times at intervals of at least 500 ms. Reopen the Custom Settings category list to retry. If the module is unavailable, Project Notice shows **未加载Z7APP.BIN** and shooting uses the stock functions. Power the camera off and on after replacing the card or module.

With the camera off, edit `Z7CONFIG.DAT` in the card root using a text editor. Use one `key=value` per line in ASCII or UTF-8. If the file is missing, settings apply only to the current session. [Settings and defaults](docs/Z7CONFIG.md)

The Z7 C 3.80 supports compatible XQD and CFexpress Type B cards. Both use the same module file, which the loader reads through the stock API at `A:\Z7APP.BIN`. Compatibility across card types and waking from standby require separate verification. Nikon requires an XQD card for stock updates starting from C 2.10 or earlier. [Nikon C 3.80 download instructions](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[简体中文](README.md) · [Credits and licenses](THIRD_PARTY_NOTICES.md)
