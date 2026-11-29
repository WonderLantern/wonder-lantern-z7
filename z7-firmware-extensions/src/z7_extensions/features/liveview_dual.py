"""Native histogram eligibility and visibility for the Z7 display."""
from ..thumb import Thumb

SPEC = {
    'gate': 0x103EBB6C,
    'gate_expected': bytes.fromhex('2e4810b5002490f88a01022812d1'),
    'widget_gate': 0x1036D58C,
    'widget_expected': bytes.fromhex('90f88a01022803d1'),
    'snapshot': 0xA201D4D0,
    'ldrb_cmp': '90f88a01 0228',
    'histogram': 0xA1827404,
    'binding': 0x1064D610 + 31 * 4,
    'masks_expected': (0x444,) * 6 + (0x440,) * 3,
    'masks_replacement': (0xCCC,) * 9,
    'video_stock_windows': (
        (0x10150770, bytes.fromhex('934b10330fe0019d')),
        (0x101506A6, bytes.fromhex('10d1')),
    ),
}


def gate_code(address, prologue, yes, no, snapshot, ldrb_cmp):
    a = Thumb(address)
    if prologue:
        a.emit('10b5 0024')  # Native push {r4,lr}; movs r4,#0.
        a.load(0, 'snapshot', snapshot)
    a.emit(ldrb_cmp)  # ldrb.w r0,[r0,#state]; cmp r0,#2.
    a.branch(0, 'accepted')
    a.emit('0328')
    a.branch(0, 'accepted')
    a.load(3, 'no', no | 1)
    a.emit('1847')
    a.label('accepted')
    a.load(3, 'yes', yes | 1)
    a.emit('1847')
    return a.finish()
