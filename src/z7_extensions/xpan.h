// SPDX-License-Identifier: MIT
// Adapted from JKWTCN's Z7II Extensions photo_xpan/xpan.c (2026).
#define XPAN SETTINGS[Z7_WIFI_5GHZ_SLOT + 3]
#define XPAN_WORD(a) (*(volatile const uint32_t *)(uintptr_t)(a))
#define XPAN_BYTE(a) (*(volatile const uint8_t *)(uintptr_t)(a))

static int photo_canvas(unsigned output)
{
    unsigned pages = XPAN_WORD(0xa181f91c);
    unsigned menu = XPAN_BYTE(0xa182ed2c), playback = XPAN_BYTE(0xa183de04);
    // The level widget can be inactive on either screen. Use the native
    // display ID that also drives the primary size service.
    return !REMOVED && XPAN_WORD(0xa181c764) == (output ? 4u : 1u) &&
        !XPAN_WORD(0xa24e1e00) && !XPAN_BYTE(0xa201d510) &&
        XPAN_BYTE(0xa1815cdc) != 13 && XPAN_BYTE(0xa201d65a) != 4 &&
        (!menu || menu == 4) && (!playback || playback == 4) &&
        !(pages & 3) && pages >= 0xa1800000 && pages <= 0xac3ffff0 &&
        !XPAN_WORD(pages + 8);
}

#if defined(Z7_HPP) && defined(Z7_HOLD_STATE)
#include "burst_marks.h"
#endif

// Reserve the next two words after the preference for the last painted
// canvas per output. Never dereference a remembered pointer.
void xpan_publish(uint32_t *pixels)
{
    unsigned output = XPAN_BYTE(0xa18237c6);
    if ((output != 0 && output != 2) || !pixels || ((uintptr_t)pixels & 3)) return;
    volatile uint32_t *last = SETTINGS + Z7_WIFI_5GHZ_SLOT + 4 + output / 2;
    int painted = *last == (uintptr_t)pixels;
#if defined(Z7_HPP) && defined(Z7_HOLD_STATE)
    int marks = burst_marks_visible(output);
    int marked = burst_canvas(output) == (uintptr_t)pixels;
    if (!XPAN && !painted && !marks && !marked) return;
#else
    if (!XPAN && !painted) return;
#endif
    const uint16_t *size = FW(const uint16_t *(*)(unsigned), 0x103fa36a)(0);
    unsigned w = output ? 1280 : 720, h = output ? 960 : 480;
    if (!size || size[0] != w || size[1] != h) return;
    unsigned area = XPAN_WORD(0xa24e3044);
    int show = XPAN == 1 && photo_canvas(output) && (area == 0 || area == 1 || area == 4);
#if defined(Z7_HPP) && defined(Z7_HOLD_STATE)
    if (marks || marked)
        burst_marks(pixels, output, marks);
#endif
    if (!show && !painted) return;
    unsigned edge = (h - (w * 24 + 32) / 65) / 2;
    unsigned top = (h - (area == 4 ? w * 9 / 16 : w * 2 / 3)) / 2;
    const uint32_t shade = 0xc0010101;
    for (unsigned y = 0; y < edge; ++y) {
        int fill = show && y >= top;
        for (unsigned side = 0; side < 2; ++side) {
            uint32_t *row = pixels + (side ? h - 1 - y : y) * w;
            for (unsigned x = 0; x < w; ++x) {
                uint32_t value = row[x];
                if (fill && !(value >> 24)) row[x] = shade;
                if (!fill && painted && value == shade) row[x] = 0;
            }
        }
    }
    *last = show ? (uintptr_t)pixels : 0;
}

// The ordinary HUD can complete an entire GPU paint walk without a CPU
// publication. Finish that walk under Nikon's drawing lock before compositing.
// See tylermcm's original Z7 splash.h for the task and lock sequence.
void xpan_after_paint(void)
{
    unsigned output = XPAN_BYTE(0xa18237c6);
    if (output != 0 && output != 2) return;
    if (!SETTINGS[Z7_WIFI_5GHZ_SLOT + 4 + output / 2] && (!XPAN || !photo_canvas(output))) {
#if defined(Z7_HPP) && defined(Z7_HOLD_STATE)
        if (!burst_canvas(output) && !burst_marks_visible(output)) return;
#else
        return;
#endif
    }
    FW(void (*)(void), 0x10413ff4)();
    // The EVF may have a different registered GPU target. Finish the
    // queue without switching targets. Publisher 0 always resolves the
    // primary handle and validates its dimensions before touching pixels.
    if (output == XPAN_BYTE(0xa18237c6) &&
        (output == 2 || FW(unsigned (*)(void), 0x10414756)() == 2)) {
        FW(void (*)(void), 0x1042eb0e)();
        FW(void (*)(unsigned), 0x103fcb46)(0);
    }
    FW(void (*)(void), 0x10413ffa)();
}
