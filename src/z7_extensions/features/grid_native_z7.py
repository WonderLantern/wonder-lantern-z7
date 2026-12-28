# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
"""Independent Z7 third-value grid research; no installation clearance.

Store 0=Off, 1=4x4, 2=3x3 in Nikon's existing 32-bit grid scalar. Normalize
only 2 to boolean On at the native scalar-get API. Owned geometry/menu code
reads the stored value directly. The original 89-record storage format and
native setter/save/reset policy remain intact. Off forgets the previous type.
Stock code loads the scalar and treats 2 as Off in its audited menu/display
consumers; this is a selected-consumer result, not exhaustive compatibility.
"""
import struct

from .. import preferences
from ..assembly import assemble, constant, invoke, jump

RAW, GETTER = 0xA24F182C, 0x10070234
EXPECTED = bytes.fromhex('38b50c4600212160')


def tail(address):
    return f'.balign 4; ldr.w pc,[pc,#0]; .word {address | 1};'


def configure(plan, grid_functions, code, thirds_table, choices=None):
    im = plan.image
    if im.read(GETTER, 8) != EXPECTED:
        raise ValueError('Unexpected original Z7 scalar getter')
    # Native property index is recovered through its group descriptor and
    # validated by instruction tests. Pin its type and actual storage pointer.
    descriptor = im.words(0x114D30CC, 4)
    if descriptor[0] != 7 or descriptor[2] != RAW:
        raise ValueError('Unexpected original grid scalar descriptor')
    c, call = constant, invoke
    original = reader = None
    firmware_menu = getattr(plan, "firmware_menu", False)
    if not firmware_menu:
        original = plan.alloc(bytes(64))
        reader = plan.alloc(bytes(160))
        plan.put(original, assemble(f'''
            push {{r3-r5,lr}}; mov r4,r1; movs r1,#0; str r1,[r4];
            {tail(GETTER + 8)}
        ''', original, 64))
        plan.put(reader, assemble(f'''
            push {{r4-r8,lr}}; mov r4,r0; mov r5,r1; {call(original)}
            mrs r7,apsr; mov r6,r0; {c('r0', 0x102D)} cmp r4,r0; bne unchanged;
            cmp r6,#1; bne unchanged; ldr r0,[r5]; cmp r0,#2; bne unchanged;
            movs r0,#1; str r0,[r5];
            unchanged: mov r0,r6; msr APSR_nzcvq,r7; pop {{r4-r8,pc}};
        ''', reader, 160))
        plan.edit(GETTER, jump(GETTER, reader, 8), 'Normalize native grid third value at scalar reads', EXPECTED)
    code['geometry'] = f'''
        push {{r1,r2}}; {c('r0', 0x1064FD90)} {c('r1', RAW)} ldr r2,[r1];
        cmp r2,#2; bne chosen; {c('r0', thirds_table)}
        chosen: pop {{r1,r2}}; add.w r7,r0,r6,lsl #5;
        ldrh r0,[r7,#10]; mov r9,r0; adds r0,r0,#1;
        {tail(0x10376E9C)}
    '''
    code['fourths'] = tail(0x104F5588)
    code['thirds'] = f'movs r1,#2; {c("r0", 0x102D)} {tail(0x104065B0)}'
    start, end = code['enter'].index('select:'), code['enter'].index('mark:')
    selection = f'''
        select: {c('r0', RAW)} ldr r0,[r0]; {c('r1', 0x1902)}
        cmp r0,#1; beq fourths; cmp r0,#2; bne mark;
        {c('r1', 0x7A30)} b mark;
        fourths: {c('r1', 0x1901)}
    '''
    code['enter'] = code['enter'][:start] + selection + code['enter'][end:]
    # No RAM choice or custom heap reservation is used by this experiment.
    del code['cold']
    grid_functions.pop('cold')
    plan.features['grid_native'] = dict(raw_scalar=hex(RAW), property='0x102D',
        stored_values={'Off': 0, '4x4': 1, '3x3': 2}, native_read_value_for_3x3=1,
        native_records=89, custom_journal_hooks=False, custom_workspace=False,
        limitations=['Emulator-only experiment; physical installation not cleared.',
                     'Stock selected menu/display consumers treat stored 2 as Off.',
                     'Generic property consumers, user presets and shutdown need validation.',
                     'Off resets the stored choice; no independent last-type memory.'])
    if firmware_menu:
        plan.features['grid_native'].update(getter=hex(GETTER), stock_d9_master=True)
        del plan.features['grid_native']['native_read_value_for_3x3']
    else:
        plan.features['grid_native'].update(getter=hex(GETTER), reader=hex(reader),
                                           original_getter=hex(original))
    if choices is not None:
        configure_layouts(plan, code, thirds_table, reader, original, choices)


def configure_layouts(plan, code, thirds_table, reader, original, choices):
    """Select native geometry and normalize the enabled layouts to On."""
    c, call = constant, invoke
    normalized_values = [value for _, _, _, value, _ in choices if value > 1]
    # Preserve the released six-layout build's instruction encoding.
    if normalized_values == [2, 3, 4, 5]:
        value_gate = 'subs r0,#2; cmp r0,#3; bhi unchanged;'
    else:
        value_gate = ''.join(f'cmp r0,#{value}; beq enabled; ' for value in normalized_values)
        value_gate += 'b unchanged; enabled: '
    raw = preferences.address(plan, RAW)
    if reader is not None:
        projected_value = (f"{c('r0', raw)} ldr r0,[r0]; cbz r0,projected; movs r0,#1; projected: "
                           if raw != RAW else f"ldr r0,[r5]; {value_gate} movs r0,#1; ")
        plan.put(reader, assemble(f'''
            push {{r4-r8,lr}}; mov r4,r0; mov r5,r1; {call(original)}
            mrs r7,apsr; mov r6,r0; {c('r0', 0x102D)} cmp r4,r0; bne unchanged;
            cmp r6,#1; bne unchanged; {projected_value} str r0,[r5];
            unchanged: mov r0,r6; msr APSR_nzcvq,r7; pop {{r4-r8,pc}};
        ''', reader, 160))
    tables = {1: 0x1064FD90, 2: thirds_table}
    for _, _, _, value, count in choices[2:-1]:
        if count == 2:
            tables[value] = thirds_table
            continue
        table = bytearray(plan.image.read(0x1064FD90, 96))
        for record in range(3):
            for offset in (10, 22):
                struct.pack_into('<H', table, record * 32 + offset, count)
        tables[value] = plan.alloc(table)
    select_table = ''.join(f'cmp r2,#{value}; bne next{value}; '
                           f'{c("r0", table)} b chosen; next{value}: '
                           for value, table in tables.items() if value != 1)
    code['geometry'] = f'''
        push {{r1,r2}}; {c('r0', 0x1064FD90)} {c('r1', raw)} ldr r2,[r1];
        {select_table}
        chosen: pop {{r1,r2}}; add.w r7,r0,r6,lsl #5;
        ldrh r0,[r7,#10]; mov r9,r0; adds r0,r0,#1;
        {tail(0x10376E9C)}
    '''
    selection = f"select: {c('r0', raw)} ldr r0,[r0]; {c('r1', 0x1902)} "
    for name, _, control, value, _ in choices[:-1]:
        selection += f'cmp r0,#{value}; bne next_{name}; {c("r1", control)} b mark; next_{name}: '
        if name not in ('fourths', 'thirds'):
            code[name] = f'movs r1,#{value}; {c("r0", 0x102D)} {tail(0x104065B0)}'
    start, end = code['enter'].index('select:'), code['enter'].index('mark:')
    code['enter'] = code['enter'][:start] + selection + code['enter'][end:]
    if raw != RAW:
        firmware_menu = getattr(plan, "firmware_menu", False)
        if firmware_menu:
            _install_grid_visibility(plan, raw)
        for name, _, _, value, _ in choices:
            # Returning to live view already rebuilds the native grid from
            # d9 and our geometry table. The settings screen only saves the
            # selection, since calling the show routine here draws over MENU.
            refresh = "" if firmware_menu else f"""
                movs r0,#1; cbnz r4,show;
                {call(0x1037723A)} b done;
                show: {call(0x10377236)}
                done:
            """
            code[name] = f"""
                push {{r4,lr}}; {c('r0', raw)} movs r4,#{value}; str r4,[r0];
                {call(preferences.save_target(plan))}
                {refresh} movs r0,#0; pop {{r4,pc}};
            """
    if 3 not in tables:
        plan.features['grid_native'].update(
            stored_values={label: value for _, label, _, value, _ in choices},
            normalized_values=normalized_values,
            layout_tables={str(value): hex(table) for value, table in tables.items()},
            limitations=['Emulator-only experiment; no hardware installation clearance.',
                         'Stock selected menu/display consumers treat stored 2 and 4 as Off.',
                         'Off stores zero and forgets the previous layout.'])
        if getattr(plan, "firmware_menu", False):
            plan.features['grid_native'].update(normalized_values=[], limitations=[
                'Grid display requires the stock d9 switch to be On.',
            ])
        return
    # The native descriptor has independent first-line origins and repeat
    # intervals. Adjust these only after Nikon has computed viewport/crop/style.
    # Q16 25033/65536 approximates 1/phi^2. Mirror the second line around the
    # center; do not confuse golden-ratio spacing with evenly spaced thirds.
    post = plan.alloc(bytes(224))
    axes = ''
    for span, origin, interval in ((16, 2, 8), (4, 12, 20)):
        axes += f'''
            ldr r5,[r4,#{span}]; mul r6,r5,r7; lsr r6,r6,#16;
            ldrsh r0,[r4,#{origin}]; ldrh r1,[r4,#{interval}];
            sub r0,r0,r1; add r0,r0,r6; strh r0,[r4,#{origin}];
            sub r5,r5,r6; sub r5,r5,r6; strh r5,[r4,#{interval}];
        '''
    plan.put(post, assemble(f'''
        push {{r0-r3}}; mrs r8,apsr; {c('r0', RAW)} ldr r0,[r0]; cmp r0,#3; bne done;
        {c('r4', 0xA2020C2C)} {c('r7', 25033)} {axes}
        done: msr APSR_nzcvq,r8; pop {{r0-r3}};
        ldrb.w r0,[sp,#0x28]; cmp r0,#0; bne finished;
        movs r1,#0; movs r0,#0x33; {call(0x103EA7B6)}
        finished:
        {tail(0x10376F8A)}
    ''', post, 224))
    plan.edit(0x10376F7A, jump(0x10376F7A, post, 16),
              'Adjust golden-ratio first origins and line intervals at native geometry return',
              bytes.fromhex('9df82800002803d10021332073f016fc'))
    plan.features['grid_native'].update(
        stored_values={label: value for _, label, _, value, _ in choices},
        normalized_values=[2, 3, 4, 5], post_geometry=hex(post),
        layout_tables={str(value): hex(table) for value, table in tables.items()},
        golden_ratio_q16=25033, golden_second_line='Mirrored around viewport center',
        limitations=['Additional layouts are emulator-only; no hardware installation clearance.',
                     'Stock selected menu/display consumers treat stored 2..5 as Off.',
                     'Generic property consumers, user presets and shutdown need validation.',
                     'Off stores zero and forgets the previous layout.'])


def _install_grid_visibility(plan, raw):
    site = 0x10377060
    target = plan.alloc(assemble(f"""
        push.w {{r4-r8,sb,sl,lr}}; movs r6,#0;
        mov sb,r0; cbz r0,done;
        {constant('r5', raw)} ldr r5,[r5]; cbnz r5,done;
        mov sb,r6;
        done: {tail(site + 8)}
    """, plan.address, 128))
    plan.edit(site, jump(site, target, 8), "Honor the card grid Off choice in the native renderer",
              bytes.fromhex('2de9f04700268146'))
