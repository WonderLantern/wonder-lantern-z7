"""Resolve preference storage and persistence for the selected build plan."""


def address(plan, native):
    return getattr(plan, "card_preferences", {}).get(native, native)


def save_target(plan):
    return getattr(plan, "card_save", 0x10117860)
