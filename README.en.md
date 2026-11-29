# Wonder Lantern Z7

Experimental V1.6 card extensions for the Nikon Z7 running C 3.80. The module provides 3×3 and 2×2 grids, a combined histogram and horizon, a Type A horizon, battery percentage, focal length, f8 double-press ISO, f9 temporary AF-C, and f10 joystick navigation in MENU and photo playback. Playback remaps the four directions and retains the original center-button action.

Supply your own unmodified `Z_7_0380.bin`. The build produces the resident loader `EG161080.BIN` and the signed card module `Z7APP.BIN`. Installation and physical-card playback remain unverified for this build. [Implementation and validation](docs/DISPLAY_V4.md) · [Risk notice](RISK_NOTICE.md)

## Build

Install Python 3.10+, Clang, LLD and OpenSSL. Use Python 3.12+ when also building QEMU. Run from this repository. Keep the same private key for future module updates.

```bash
python -m pip install ./z7-firmware-extensions
z7-extensions keygen --key .private/keys/z7.pem --public-key .private/keys/z7.pub.pem
z7-extensions build --source /path/to/Z_7_0380.bin --key .private/keys/z7.pem \
  --output .private/build/card-v16 --no-qemu
```

Use `--llvm-bin` to locate Clang and LLD explicitly. The `module` subcommand builds just the signed card file and its manifest. Match its `contract_sha256` to the installed loader and use the same signing key.

Firmware-only builds are the default. To build the emulator as well, clone [FenchylFeng/z7-qemu](https://github.com/FenchylFeng/z7-qemu) separately and use `--with-qemu /path/to/z7-qemu`. Use `--qemu-work-dir` and `--qemu-archive` for an existing build directory and source archive.

## Card and activation

On each cold boot, open Custom Settings → Shooting/display → d9 Framing grid display to activate the extension. The loader reads `Z7APP.BIN` from the card root and keeps a valid module in RAM for that session. Cold boot again after replacing or removing the module. If the file is unavailable or invalid, the loader dispatches to stock functionality.

The same file is used on supported XQD and CFexpress Type B cards through the camera's file API. Media-specific mount, wake and cold-boot behavior require physical verification. [Nikon C 3.80 download and media requirements](https://downloadcenter.nikonimglib.com/en/download/fw/558.html)

[中文](README.md) · [Credits and licenses](z7-firmware-extensions/THIRD_PARTY_NOTICES.md)
