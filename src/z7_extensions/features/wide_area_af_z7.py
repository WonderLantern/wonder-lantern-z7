"""Link the Z7 wide-area subject detector adapters into the card module."""

from pathlib import Path
import struct
import subprocess
import tempfile


PAGE, CONTROL, TITLE = 0x1C66, 0x7A59, 0x7A5C
CONTROLS = (0x7A5A, 0x7A5B)
ROW, GROUP, GROUP_STYLE = 13, 1, 0x1D
BADGE = 0xB2E
PAGE_POINTER = 0xA29F8FF8
PREFERENCE = "wide_area_af"
ON_MARKER = 1
LABEL = (0x291, "Wide-area AF detection", "宽区域AF侦测")

# Short four-byte windows use ROM veneers supplied by the resident loader.
SITES = (
    ("cv_wide_animal_stage", 0x10073CFE, "06280dd0"),
    ("cv_submit_wide_roi", 0x10073F96, "75f13ff9"),
    ("cv_wide_video_window", 0x100B734A, "062901d1"),
    ("cv_wide_detection_window", 0x100B8F12, "fff758ff"),
    ("cv_keep_wide_subject", 0x100BB242, "062d09d0"),
    ("cv_route_wide_subject", 0x100BB310, "0628d3d1"),
    ("af_select_subject", 0x10169E56, "96f82000dff880a24ff0010b"),
    ("af_preview_job", 0x1016A0A6, "04f1800000210646fff78afe"),
    ("af_frame_job", 0x1016B27C, "286842f6701101444046fef79efd"),
    ("af_publish_subject", 0x1016E01A, "062804d0032169700020"),
    ("af_display_mode", 0x1036629C, "70b590f8441000240729"),
    ("af_display_position", 0x10365D74, "e16e91f84430062b08d0"),
    ("af_draw_wide_outline", 0x10436A24, "d8f8044040463a465946"),
)


def install(plan, clang, lld):
    from ..card_plan import Hook

    start = plan.address
    with tempfile.TemporaryDirectory(prefix="z7-wide-af-") as tmp:
        directory = Path(tmp)
        linker = directory / "af.ld"
        obj = directory / "af.o"
        binary = directory / "af.bin"
        symbols = tuple(name for name, _, _ in SITES) + ("af_subject_inside_roi",)
        entries = " ".join(f"LONG({name} & ~1);" for name in symbols)
        linker.write_text(f"""ENTRY(af_preview_job)
SECTIONS {{
 . = {start:#x};
 .entries : {{ {entries} }}
 .text : {{ *(.text*) . = ALIGN(4); }}
 /DISCARD/ : {{ *(.comment*) *(.ARM.attributes*) }}
}}
""", encoding="ascii")
        subprocess.run([clang, "--target=arm-none-eabi", "-mcpu=cortex-a15", "-mthumb",
                        "-c", Path(__file__).with_suffix(".S"), "-o", obj], check=True)
        subprocess.run([lld, "-T", linker, "--oformat=binary", obj, "-o", binary], check=True)
        data = binary.read_bytes()
    addresses = struct.unpack_from(f"<{len(symbols)}I", data)
    if any(address % 4 or not start + len(symbols) * 4 <= address < start + len(data)
           for address in addresses):
        raise ValueError("Invalid wide-area AF adapter entry")
    plan.alloc(data)
    preference = plan.card_preferences[PREFERENCE]
    functions = dict(zip(symbols, addresses, strict=True))
    plan.features["wide_area_af"].update(
        functions={name: hex(address) for name, address in functions.items()},
        a4_modes=dict(face=1, face_eye=2, animal=3, off=0),
        live_af_area=4,
    )
    return [Hook(site, bytes.fromhex(expected), functions[name], enabled_by=preference)
            for name, site, expected in SITES]
