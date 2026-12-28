"""Let the Z7 sub-selector navigate settings, the i menu and photo playback."""

from .. import preferences
from ..assembly import assemble, constant, invoke, jump
from ..platform.z7_380 import I_MENU_STATE, SHOOTING_UI_STATE
from .grid_z7 import tail

PAGE, CONTROL, TITLE = 0x1C65, 0x7A55, 0x7A58
CONTROLS = (0x7A56, 0x7A57)
BADGE = 0x770
PAGE_POINTER = 0xA29F8FF4
PREFERENCE = 0xA24F2DA6
ON_MARKER = 0xBD62
LABEL = (0x291, "Joystick menu navigation", "副选择器操作菜单")

HOOK = 0x101B493E
HOOK_BYTES = bytes.fromhex("014628483022983810b5bcf768e8")
INPUT_REPORT = 0xA1F90BF0
MENU_STACK = 0xA181F91C
MENU_ROOT = 0x00010002
PLAYBACK_TASK = 0xA183DD90
PLAYBACK_ACTIVE = PLAYBACK_TASK + 0x74
PLAYBACK_PAGE_TYPE = 3
JOYSTICK_DIRECTIONS = 0xFF
CARDINAL_DIRECTIONS = 0xF0
JOYSTICK_CENTER = 0x8000


def install(plan, *, playback=False):
    image = plan.image
    if (image.words(0xA18C2190 + 55 * 12, 3)[:2] != (0xA24F24F8, 0x9A0)
            or image.words(0x114D3F10, 6) != (0x21, 0xA24F2D84, 0x114DFF2C,
                                               7, 4, 0xA24F2DA8)
            or image.words(0xA1816264, 3) != (JOYSTICK_CENTER, 1, 0x1054)):
        raise ValueError("Unexpected sub-selector mapping or settings padding")

    other_root = "photo_playback" if playback else "done"
    playback_code = ""
    if playback:
        # The GuiPlEv1 task enters phase 1 while running the playback GUI.
        # Its native pages use type 3 in the low halfword of the page ID.
        if (image.words(PLAYBACK_TASK + 0x74, 2) != (4, 0x105017C9)
                or image.read(0x10500778, 8) != bytes.fromhex("d948002164f753fc")
                or image.read(0x10404C42, 6) != bytes.fromhex("10b5fff717fe")):
            raise ValueError("Unexpected playback task or page dispatcher")
        playback_code = f"""
            photo_playback:
            uxth r1,r1; cmp r1,#{PLAYBACK_PAGE_TYPE}; bne done;
            {constant('r1', PLAYBACK_ACTIVE)} ldrb r1,[r1];
            cmp r1,#1; beq remap;
            bx lr;
        """

    af = getattr(plan, "photo_af_entries", {})
    editor_entry = af.get("z7_card_af_editor_active")
    editor = ""
    if editor_entry:
        # The size editor supports both controls even when menu navigation is off.
        editor = f"""
            ldr r2,[r0,#8]; movw r3,#{JOYSTICK_DIRECTIONS | JOYSTICK_CENTER};
            tst r2,r3; beq preference;
            push {{r0,lr}}; {invoke(editor_entry)} mov r3,r0; pop.w {{r0,lr}};
            cbnz r3,remap;
            preference:
        """

    preference = (f"{constant('r1', plan.f2_options + 5 * 4)} ldr r2,[r1,#8]; cmp r2,#1; bne done;"
                  f"ldr r2,[r1,#12]; cbnz r2,done;"
                  f"ldr r1,[r1]; cmp r1,#1; bne done;"
                  if af else f"{constant('r1', preferences.address(plan, PREFERENCE))} ldrh r1,[r1];"
                             f"movw r2,#{ON_MARKER}; cmp r1,r2; bne done;")
    # Translate the input service's copy before it computes edges. The
    # original debounce and repeat logic sees the same bits as for the d-pad and OK.
    code = assemble(f"""
        {editor}
        {preference}
        {constant('r1', SHOOTING_UI_STATE)} ldrb r1,[r1];
        cmp r1,#{I_MENU_STATE}; beq remap;
        {constant('r1', MENU_STACK)} ldr r1,[r1]; cbz r1,done;
        ldr r2,[r1,#8]; cbz r2,done;
        ldr r1,[r1,#12]; cbz r1,done;
        ldr r1,[r1]; cbz r1,done;
        ldr r1,[r1]; {constant('r2', MENU_ROOT)} cmp r1,r2; bne {other_root};

        remap: ldr r2,[r0,#8]; and r3,r2,#{CARDINAL_DIRECTIONS};
        tst r2,#{JOYSTICK_CENTER};
        bic r2,r2,#{JOYSTICK_DIRECTIONS}; bic r2,r2,#{JOYSTICK_CENTER};
        str r2,[r0,#8];
        ldr r2,[r0]; orr.w r2,r2,r3; str r2,[r0];
        beq done;
        ldr r2,[r0,#4]; orr r2,r2,#1; str r2,[r0,#4];
        done: bx lr;
        {playback_code}
    """, plan.address, 256)
    handler = plan.alloc(code)
    photo_input = f"mov r0,r4; {invoke(af['z7_card_photo_input'])}" if af else ""
    wide_input = f"mov r0,r4; {invoke(af['z7_custom_wide_input'])}" if af else ""
    # Replay the original copy and the r4 state pointer before notification.
    publish = plan.alloc(assemble(f"""
        push {{r4,lr}}; mov r1,r0; {constant('r4', INPUT_REPORT)}
        mov r0,r4; movs r2,#0x30; {invoke(0x10170A1C, thumb=False)}
        {photo_input}
        mov r0,r4; {invoke(handler)}
        {wide_input}
        {constant('r4', 0xA1815A74)}
        {tail(0x101B494E)}
    """, plan.address, 128 if af else 64))
    description = "Use the sub-selector in the main settings menus and i menu"
    if playback:
        description += " and photo playback"
    plan.edit(HOOK, jump(HOOK, publish, len(HOOK_BYTES)), description, HOOK_BYTES)
    plan.features["menu_joystick"] = dict(
        input_hook=hex(HOOK), handler=hex(handler), menu_root=hex(MENU_ROOT),
        directions=["right", "left", "up", "down"], center="OK",
        i_menu=dict(shooting_state=I_MENU_STATE, center="OK", directions="multi-selector"),
    )
    if playback:
        plan.features["menu_joystick"]["photo_playback"] = dict(
            task_phase=hex(PLAYBACK_ACTIVE), active_phase=1, page_type=PLAYBACK_PAGE_TYPE, center="OK",
        )
