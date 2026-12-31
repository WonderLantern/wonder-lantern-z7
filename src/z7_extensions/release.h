/* C 3.80 photo release selector. Nikon sees only its own property values. */
typedef struct {
    unsigned mode, saved_depth, active, owns_depth, busy, enabled;
} ReleaseState;
#define RELEASE ((volatile ReleaseState *)Z7_HPP)
#define GET_PROP(id) FW(unsigned (*)(unsigned), 0x104065a4)(id)
#define SET_PROP(id, v) FW(unsigned (*)(unsigned, unsigned), 0x104065b0)(id, v)

static void release_depth(unsigned raw)
{
    if (raw && RELEASE->active) {
        if (!RELEASE->owns_depth) {
            RELEASE->saved_depth = GET_PROP(0x507);
            RELEASE->owns_depth = 1;
        }
        if (GET_PROP(0x507))
            SET_PROP(0x507, 0);
    } else if (RELEASE->owns_depth) {
        SET_PROP(0x507, RELEASE->saved_depth);
        RELEASE->owns_depth = 0;
    }
}

static void release_speed(unsigned active)
{
    static const unsigned stock[] = {111,120,111,120,125,151};
    volatile unsigned *row = (volatile unsigned *)0xa18b6c6c;
    RELEASE->active = active;
    release_depth(GET_PROP(0x501) <= 1);
    for (unsigned i = 0; i < 6; ++i)
        row[i] = active ? 80 : stock[i];
    *(volatile unsigned *)0xa1843cd0 = active ? HPP_ICON : 0x1467;
    /* H+ and H++ share the same Nikon property. Invalidate both native
     * release status bitmaps even when no property notification fires. */
    __asm volatile("dmb ish" ::: "memory");
    *(volatile unsigned char *)0xa182847c = 1;
    *(volatile unsigned char *)0xa18284ac = 1;
}

unsigned hpp_sync(void)
{
    unsigned mode = GET_PROP(7) ? 5 : GET_PROP(0x208) ? 1 + GET_PROP(0x209) : 0;
    if (RELEASE->active && mode == 3)
        mode = 4;
    return RELEASE->mode = mode;
}

void hpp_apply(unsigned mode)
{
    if (mode > 5 || (mode == 4 && !RELEASE->enabled) || RELEASE->busy)
        return;
    RELEASE->busy = 1;
    if (RELEASE->active && mode != 4)
        release_speed(0);
    SET_PROP(7, mode == 5);
    if (mode != 5) {
        SET_PROP(0x208, mode != 0);
        if (mode)
            SET_PROP(0x209, mode == 4 ? 2 : mode - 1);
    }
    if (mode == 4 && GET_PROP(7) == 0 && GET_PROP(0x208) == 1 && GET_PROP(0x209) == 2)
        release_speed(1);
    hpp_sync();
    RELEASE->busy = 0;
}

unsigned hpp_step(unsigned event)
{
    unsigned before = hpp_sync();
    hpp_apply((before + (event == 0x40 ? 5 : 1)) % 6);
    return before | (RELEASE->mode << 8);
}

void hpp_changed(unsigned id, unsigned value)
{
    if (RELEASE->busy || !RELEASE->active)
        return;
    RELEASE->busy = 1;
    if ((id == 7 && value) || (id == 0x208 && value != 1) || (id == 0x209 && value != 2))
        release_speed(0);
    if (id == 0x501)
        release_depth(value <= 1);
    RELEASE->busy = 0;
}

void config_save(void);

void hpp_set_enabled(unsigned enabled)
{
    if (enabled == RELEASE->enabled)
        return;
    if (!enabled && RELEASE->active)
        hpp_apply(3);
    RELEASE->enabled = enabled;
    config_save();
}

/* Called only for the selected f2 binding while the photo display owns input. */
void hpp_dial(int main, int sub)
{
    if (main) {
        unsigned mode = hpp_sync();
        int count = RELEASE->enabled ? 6 : 5;
        int next = (mode == 5 && count == 5 ? 4 : (int)mode) + main % count;
        next = (next + count) % count;
        hpp_apply(next == 4 && count == 5 ? 5 : next);
        return;
    }
    unsigned mode = hpp_sync();
    if (mode == 1 || mode == 5) {
        unsigned id = mode == 1 ? 0x1022 : 0x101b;
        int count = mode == 1 ? 5 : 4;
        int next = (int)GET_PROP(id) - sub % count;
        SET_PROP(id, (next + count) % count);
    }
}
