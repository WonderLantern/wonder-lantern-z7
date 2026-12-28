"""Allow FX framing with any mounted lens, including DX lenses.

Stock behavior: the lens state machine at 0x1015F416 queries the mounted
lens (0x400b / 0x1019 data reads) and, for a DX lens, publishes property
0x1C1C with value 0 before recording the publish. Consumers treat
"0x1C1C == 0 while 0x1C14 != 0" as "DX lens attached":

- the menu feature 0xD availability check 0x10409AE2 hides the photo
  "Choose image area" row, its page 0x33 and the i-menu entry,
- the still/develop path 0x1035BCAA forces the DX crop,
- the dialog path 0x10499020 shows the DX-lens notice.

This feature hooks the publish window at 0x1015F466 (mov r1,r7; mov r0,r4;
bl 0x101645EC; str.w r4,[r8]) and publishes 0x1C1C as 1 for every lens, so
the camera always behaves as if an FX-capable lens were mounted. The lens
context byte at [ctx+0x17] still records the detected DX state and the
publish event itself is preserved; only the published value changes.

Without the card module the resident dispatch replays the stock window, so
removing Z7APP.BIN restores the original DX-lens behavior.
"""

from ..assembly import assemble, invoke
from ..card_plan import Hook
from .grid_z7 import tail

PUBLISH = 0x101645EC
PROPERTY = 0x1C1C
SITE = 0x1015F466
STOCK = bytes.fromhex("3946204605f0bff8c8f80040")
RESUME = 0x1015F472


def install(plan):
    code = plan.alloc(assemble(
        "movs r1,#1;"
        "mov r0,r4;"
        + invoke(PUBLISH) +
        "str.w r4,[r8];"
        + tail(RESUME),
        plan.address, 96))
    plan.features["fx_image_area"] = dict(
        site=hex(SITE), stock_hex=STOCK.hex(), entry=hex(code),
        property=hex(PROPERTY), published_value=1,
        behavior="publish 0x1C1C as 1 (FX capable) for any mounted lens",
        stock_restore="resident dispatch replays the original window")
    return [Hook(SITE, STOCK, code)]
