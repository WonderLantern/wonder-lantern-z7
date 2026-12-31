/* Only the primary photo HUD is writable here. Never paint into Nikon's
 * preview buffers. Keep a separate marker lifetime for each controller. */
typedef struct {
    uint32_t plane[2];
    uintptr_t canvas[2];
} BurstMarks;
#define MARKS ((volatile BurstMarks *)(Z7_HOLD_STATE + 24))

static int burst_selected(void)
{
    return RELEASE->enabled && !XPAN_WORD(0xa24e1b80) &&
           XPAN_WORD(0xa24e2e20) == 1 && XPAN_WORD(0xa24e2e24) == 2;
}

static void burst_plane_event(unsigned controller, unsigned command, int held)
{
    unsigned index = controller == 0x4000;
    if (command) {
        // A new preview supersedes the pending exposure even if the
        // shutter is still held down. Re-arm after the request drains.
        MARKS->plane[index] = FW(unsigned (*)(void), Z7_RELEASE_REQUESTS)() ? 8 : 0;
    } else if (!held) {
        MARKS->plane[index] = burst_selected() && capture_busy() ? XPAN_WORD(0xa1821394) & 7 : 0;
    }
}

static int burst_marks_visible(unsigned output)
{
    if (!burst_selected() || !photo_canvas(output))
        return 0;
    unsigned route = output ? 4 : 1;
    if ((XPAN_WORD(0xa1821394) & 7) != route) return 0;
    unsigned driver = XPAN_WORD(0xa180a578);
    if (driver != 0xa1801234 && driver != 0xa1801250) return 0;
    unsigned controller = XPAN_WORD(driver + 4);
    if (controller != 0x4000 && (controller || !output)) return 0;
    unsigned index = controller == 0x4000;
    unsigned state = MARKS->plane[index];
    unsigned pending = FW(unsigned (*)(void), Z7_RELEASE_REQUESTS)();
    if (!pending && (!XPAN_WORD(Z7_FULL_PRESS) || state == 8)) {
        MARKS->plane[index] = 0;
        return 0;
    }
    // A successful snapshot already contains the bars. With a native
    // retained frame, use the HUD while the exposure request is active.
    if (XPAN_WORD(Z7_HOLD_STATE) == (controller | 2)) return 0;
    return state == route || (!state && pending && XPAN_WORD(Z7_FULL_PRESS));
}

static uintptr_t burst_canvas(unsigned output)
{
    return MARKS->canvas[output / 2];
}

static void burst_marks(uint32_t *pixels, unsigned output, int show)
{
    const unsigned w = output ? 1280 : 720, h = output ? 960 : 480;
    const unsigned length = output ? 352 : 192, thickness = output ? 8 : 4;
    const unsigned inset = output ? 10 : 6;
    const uint32_t black = 0xff010101;
    for (unsigned i = 0; i < length; ++i) {
        for (unsigned j = 0; j < thickness; ++j) {
            unsigned x = (w - length) / 2 + i;
            unsigned y = (h - length) / 2 + i;
            unsigned d = inset + j;
            unsigned points[] = {d*w+x, (h-1-d)*w+x, y*w+d, y*w+w-1-d};
            for (unsigned k = 0; k < 4; ++k) {
                uint32_t *pixel = pixels + points[k];
                if (show && !(*pixel >> 24)) *pixel = black;
                if (!show && *pixel == black) *pixel = 0;
            }
        }
    }
    MARKS->canvas[output / 2] = show ? (uintptr_t)pixels : 0;
}
#undef MARKS
