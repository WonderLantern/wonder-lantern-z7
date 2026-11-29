# Wonder Lantern Z7

Experimental V1.6 card extensions for the Nikon Z7 running C 3.80. The module provides 3×3 and 2×2 grids, a combined histogram and horizon, a Type A horizon, battery percentage, focal length, f8 double-press ISO, f9 temporary AF-C, and f10 joystick navigation in MENU and photo playback. With f10 on, the four directions act as the multi selector and a center press acts as OK.

Supply your own unmodified `Z_7_0380.bin`. The build produces the resident loader `EG161080.BIN` and the signed card module `Z7APP.BIN`. Installation and physical-card playback remain unverified for this build. [Implementation and validation](docs/SIDELOADING.md) · [Risk notice](RISK_NOTICE.md)

## Build

Install Python 3.10+, Clang, LLD and OpenSSL. Use Python 3.12+ when also building QEMU. Run from this repository. Keep the same private key for future module updates.

```bash
python -m pip install .
z7-extensions keygen --key .private/keys/z7.pem --public-key .private/keys/z7.pub.pem
z7-extensions build --source /path/to/Z_7_0380.bin --key .private/keys/z7.pem \
  --output .private/build/card-v16 --no-qemu
```

Use `--llvm-bin` to locate Clang and LLD explicitly. The `module` subcommand builds just the signed card file and its manifest. Match its `contract_sha256` to the installed loader and use the same signing key.

Firmware-only builds are the default. To build the emulator as well, clone [FenchylFeng/z7-qemu](https://github.com/FenchylFeng/z7-qemu) separately and use `--with-qemu /path/to/z7-qemu`. Use `--qemu-work-dir` and `--qemu-archive` for an existing build directory and source archive.

## Card and activation

Copy `Z7APP.BIN` and the initial `Z7MENU.DAT` to the card root. After a cold boot, the original shooting display's first battery-icon draw triggers loading. Further draws can retry up to eight attempts in total, at least 500 ms apart. Opening d9 also attempts loading. An authenticated module remains in RAM for the session. Cold boot after swapping the card or module. If the module is unavailable or invalid, the loader dispatches to stock functionality.

The card's `Z7MENU.DAT` stores the d9 grid, d12 focal-length display, and f8–f10 options. Choices confirmed in the menu are saved to the card and restored at the next load. A new settings file starts with the camera's current grid, the shortcuts off, and focal length shown on all shooting views. Keep the existing settings file when updating an existing card. Missing or invalid settings use defaults and can be adjusted for the current session.

The same file is used on supported XQD and CFexpress Type B cards through the camera's file API. Media-specific mount, wake and cold-boot behavior require physical verification. [Nikon C 3.80 download and media requirements](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[中文](README.md) · [Credits and licenses](THIRD_PARTY_NOTICES.md)
