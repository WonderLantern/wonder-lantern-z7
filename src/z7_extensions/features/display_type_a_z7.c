/* Z7 C 3.80 virtual horizon on the photo LCD and EVF GUI surfaces. */
#include <stdint.h>

#ifdef Z7_RELOCATABLE_DISPLAY
extern unsigned char z7_card_display_state[];
#define Z7_EVF_HISTORY ((uintptr_t)z7_card_display_state)
#endif

#define NATIVE(type, address) ((type)(uintptr_t)((address) | 1u))
#define MODE (*(volatile const uint8_t *)0xa18293e4u)
#define OUTPUT (*(volatile const uint8_t *)0xa18237c6u)
#define DISP (*(volatile const uint8_t *)0xa201d65au)
#define CONTROLLER (*(volatile const uint32_t *)0xa18293e8u)
#define MOVIE (*(volatile const uint32_t *)0xa24e1e00u)
#define SIZE NATIVE(const uint16_t *(*)(unsigned), 0x103fa36au)
#define SYNC NATIVE(void (*)(void), 0x103fa746u)
#define FLUSH_DRAW_QUEUE NATIVE(void (*)(void), 0x1042eb0eu)
#define PUBLISH NATIVE(void (*)(unsigned), 0x103fcb46u)
#define DIRTY NATIVE(void (*)(uint32_t, unsigned), 0x103fb302u)

#define READ_POSE NATIVE(void (*)(int32_t *), 0x104070deu)
#define READ_DIRECTION NATIVE(unsigned (*)(void), 0x104070e2u)
#define READ_BATTERY NATIVE(void (*)(uint32_t *), 0x10437684u)
enum { HORIZON_ONLY = 5 };

enum { Q16 = 65536 };

#define LCD_BUFFER (*(volatile const uint32_t *)0xa1821374u)
#define CPU_BUFFER NATIVE(uint32_t *(*)(uint32_t), 0x101e3ddeu)

enum { WIDTH = 720, HEIGHT = 480, EVF_WIDTH = 1280, EVF_HEIGHT = 960,
       CENTER_X = WIDTH / 2, CENTER_Y = HEIGHT / 2,
       Q12 = 4096, ROLL_HALF_LENGTH = 4156, PITCH_INNER = 18, PITCH_OUTER = 44,
       MASK_LEFT = 300, MASK_TOP = 180, MASK_RIGHT = 420, MASK_BOTTOM = 300,
       PITCH_MAX_DEGREES = 30, PITCH_MAX_OFFSET = 58 };

static uint32_t *canvas(uint32_t handle)
{
    uint32_t *pixels = handle ? CPU_BUFFER(handle) : 0;
    return (uintptr_t)pixels & 3 ? 0 : pixels;
}

#ifndef Z7_BATTERY_ONLY
struct Surface {
    uint32_t *pixels;
    int width, height;
    int x_offset, y_offset;
    int erased;
};

#ifdef Z7_CACHED_ONLY
struct DirtyRow { uint16_t start, end; };
#define DIRTY_ROWS ((struct DirtyRow *)(Z7_EVF_HISTORY + 128))
#define PUBLISH_RANGE NATIVE(void (*)(uint32_t *, unsigned), 0x101e9facu)

static void publish_horizon(const struct Surface *surface)
{
    unsigned first = 0, last = 0;
    for (int y = 0; y < surface->height; ++y) {
        struct DirtyRow *row = &DIRTY_ROWS[y];
        if (!row->end)
            continue;
        unsigned start = ((y * surface->width + row->start) * 4u) & ~63u;
        unsigned end = ((y * surface->width + row->end) * 4u + 63u) & ~63u;
        if (!last || start > last + 64u || end - first > 65536u) {
            if (last)
                PUBLISH_RANGE(surface->pixels + first / 4, last - first);
            first = start;
        }
        last = end;
        *row = (struct DirtyRow){0};
    }
    if (last)
        PUBLISH_RANGE(surface->pixels + first / 4, last - first);
}
#endif

static int horizon_target(void)
{
    unsigned output = OUTPUT;
    if (output > 2 || output == 1 || MODE != output + 1 || (output == 2 && MOVIE))
        return -1;
    /* The built-in LCD and EVF share the primary surface. Mode 2 uses the
       separate 960x540 external-output surface and native publisher 1. */
    const uint16_t *size = SIZE(0);
    unsigned width = output ? EVF_WIDTH : WIDTH, height = output ? EVF_HEIGHT : HEIGHT;
    return size && size[0] == width && size[1] == height ? (int)output : -1;
}

/* Reference shooting palette entries 1, 3, 40, 50 and 56. One unit in
   an alpha or color channel identifies the pixels owned by this overlay. */
static const uint32_t shadow_ink = 0x1a000001u;
static const uint32_t guide_ink = 0x66000001u;
static const uint32_t reference_ink = 0x992b2b2au;
static const uint32_t level_ink = 0xfe00ff00u;
static const uint32_t white_ink = 0xfeffffffu;

static int level_pixel(uint32_t color)
{
    return color == shadow_ink || color == guide_ink || color == reference_ink ||
           color == level_ink || color == white_ink;
}

struct Point {
    int x;
    int y;
};

static int magnitude(int value)
{
    return value < 0 ? -value : value;
}

#ifndef Z7_CACHED_ONLY
static int erase_level(uint32_t *pixels, int count)
{
    /* The previous overlay on this canvas supplies the visibility latch. */
    int was_visible = 0;
    for (int i = 0; i < count; ++i) {
        uint32_t color = pixels[i];
        if (level_pixel(color)) {
            pixels[i] = 0;
            was_visible = 1;
        }
    }
    return was_visible;
}
#endif

#if defined(Z7_CACHED_ONLY)
static void mark_pixel(struct Surface *surface, int x, int y, uint32_t color)
{
    x += surface->x_offset;
    y += surface->y_offset;
    if ((unsigned)x < (unsigned)surface->width && (unsigned)y < (unsigned)surface->height) {
        uint32_t *pixel = surface->pixels + y * surface->width + x;
        if (!color) {
            if (!level_pixel(*pixel))
                return;
            surface->erased = 1;
        } else if (*pixel >> 24) {
            return;
        }
        *pixel = color;
#ifdef Z7_CACHED_ONLY
        struct DirtyRow *row = &DIRTY_ROWS[y];
        if (!row->end || x < row->start)
            row->start = x;
        if (x >= row->end)
            row->end = x + 1;
#endif
    }
}

#else
static void mark_pixel(struct Surface *surface, int x, int y, uint32_t color)
{
    x += surface->x_offset;
    y += surface->y_offset;
    if ((unsigned)x < (unsigned)surface->width && (unsigned)y < (unsigned)surface->height) {
        uint32_t *pixel = surface->pixels + y * surface->width + x;
        if (!color) {
            if (level_pixel(*pixel)) {
                *pixel = 0;
                surface->erased = 1;
            }
        } else if (!(*pixel >> 24))
            *pixel = color;
    }
}

#endif

static void draw_reference(struct Surface *surface, uint32_t ink)
{
    /* Subtract the native 120x120 clear rectangle from the two fixed strokes. */
    for (unsigned y = 239; y < 241; ++y) {
        for (unsigned x = 258; x < MASK_LEFT; ++x)
            mark_pixel(surface, x, y, ink);
        for (unsigned x = MASK_RIGHT; x < 462; ++x)
            mark_pixel(surface, x, y, ink);
    }
    for (unsigned x = 359; x < 361; ++x) {
        for (unsigned y = 138; y < MASK_TOP; ++y)
            mark_pixel(surface, x, y, ink);
        for (unsigned y = MASK_BOTTOM; y < 342; ++y)
            mark_pixel(surface, x, y, ink);
    }
}

static int rounded_degrees(int32_t angle)
{
    int result = ((angle + Q16 / 2) >> 16) % 360;
    return result < 0 ? result + 360 : result;
}

static int32_t selected_pitch(const int32_t angles[3], unsigned direction)
{
    int32_t raw = angles[direction == 0 || direction == 3 ? 1 : 2];
    /* The reference filter excludes two closed Q16 intervals. */
    if (raw < 0 || raw > 360 * Q16 ||
        (raw >= 60 * Q16 + Q16 / 2 && raw <= 119 * Q16 + Q16 / 2) ||
        (raw >= 240 * Q16 + Q16 / 2 && raw <= 299 * Q16 + Q16 / 2))
        return -1;
    return raw;
}

static int distance_from_axis(int angle, int cycle)
{
    int remainder = angle % cycle;
    return remainder <= cycle / 2 ? remainder : cycle - remainder;
}

static int pitch_offset(int pitch)
{
    int folded = distance_from_axis(pitch, 180);
    if (folded > PITCH_MAX_DEGREES)
        folded = PITCH_MAX_DEGREES;
    int pixels = folded * PITCH_MAX_OFFSET / PITCH_MAX_DEGREES;
    return pitch < 180 ? pixels : -pixels;
}

/* Truncated Q12 sine at integer degrees, generated from the sine function. */
static int sine_q12(unsigned degrees)
{
    static const uint16_t quarter[] = {
        0, 71, 142, 214, 285, 356, 428, 499, 570, 640,
        711, 781, 851, 921, 990, 1060, 1129, 1197, 1265, 1333,
        1400, 1467, 1534, 1600, 1665, 1731, 1795, 1859, 1922, 1985,
        2048, 2109, 2170, 2230, 2290, 2349, 2407, 2465, 2521, 2577,
        2632, 2687, 2740, 2793, 2845, 2896, 2946, 2995, 3043, 3091,
        3137, 3183, 3227, 3271, 3313, 3355, 3395, 3435, 3473, 3510,
        3547, 3582, 3616, 3649, 3681, 3712, 3741, 3770, 3797, 3823,
        3848, 3872, 3895, 3917, 3937, 3956, 3974, 3991, 4006, 4020,
        4033, 4045, 4056, 4065, 4073, 4080, 4086, 4090, 4093, 4095,
        4096,
    };
    unsigned index = degrees % 90;
    unsigned quadrant = degrees / 90;
    int value = quarter[quadrant & 1 ? 90 - index : index];
    return quadrant >= 2 ? -value : value;
}

static struct Point rotate_point(int x, int shift, int cosine, int sine)
{
    int bias = shift ? Q12 / 2 : 0;
    return (struct Point){CENTER_X + ((x * cosine - shift * sine + bias) >> 12),
                          CENTER_Y + ((x * sine + shift * cosine + bias) >> 12)};
}

static void draw_line(struct Surface *surface, struct Point p, struct Point q, int width,
                      uint32_t color, int mask_center)
{
    int dx = q.x - p.x, dy = q.y - p.y;
    int horizontal = magnitude(dx) >= magnitude(dy);
    int major = horizontal ? dx : dy;
    int minor = horizontal ? dy : dx;
    int a = horizontal ? p.x : p.y;
    int b = horizontal ? p.y : p.x;
    int first = major > 0 ? a : a + major;
    int last = major > 0 ? a + major : a;
    int axis_offset = horizontal ? surface->x_offset : surface->y_offset;
    int extent = horizontal ? surface->width : surface->height;
    if (first < -axis_offset)
        first = -axis_offset;
    if (last >= extent - axis_offset)
        last = extent - axis_offset - 1;

    int length_squared = dx * dx + dy * dy;
    int64_t stroke_squared = (int64_t)width * width * length_squared;
    for (int axis = first; axis <= last; ++axis) {
        int center = b + (axis - a) * minor / major;
        for (int offset = -width; offset <= width; ++offset) {
            int x = horizontal ? axis : center + offset;
            int y = horizontal ? center + offset : axis;
            if (mask_center && x >= MASK_LEFT && x < MASK_RIGHT && y >= MASK_TOP && y < MASK_BOTTOM)
                continue;
            int rel_x = 2 * (x - p.x) + 1, rel_y = 2 * (y - p.y) + 1;
            int along = rel_x * dx + rel_y * dy;
            int normal = rel_x * dy - rel_y * dx;
            if (along >= 0 && along <= 2 * length_squared &&
                (int64_t)normal * normal <= stroke_squared)
                mark_pixel(surface, x, y, color);
        }
    }
}

static void draw_pitch(struct Surface *surface, int shift, int extension, int cosine, int sine,
                       int width, uint32_t color)
{
    int inner = PITCH_INNER + extension, outer = PITCH_OUTER + extension;
    draw_line(surface, rotate_point(outer, shift, cosine, sine),
              rotate_point(inner, shift, cosine, sine), width, color, 0);
    draw_line(surface, rotate_point(-outer, shift, cosine, sine),
              rotate_point(-inner, shift, cosine, sine), width, color, 0);
}

static void draw_level(struct Surface *surface, int roll, int pitch, int erase)
{
    int sine = sine_q12(roll);
    int cosine = sine_q12((roll + 90) % 360);
    int shift = pitch_offset(pitch);
    uint32_t roll_color = erase ? 0 : (roll % 90 == 0 ? level_ink : white_ink);
    uint32_t pitch_color = erase ? 0 : (pitch % 90 == 0 ? level_ink : white_ink);
    uint32_t shadow = erase ? 0 : shadow_ink;
    struct Point start = rotate_point(-ROLL_HALF_LENGTH, 0, cosine, sine);
    struct Point end = rotate_point(ROLL_HALF_LENGTH, 0, cosine, sine);

    /* Paint the foreground first; the existing camera HUD always has priority. */
    draw_pitch(surface, shift, 0, cosine, sine, 2, pitch_color);
    draw_pitch(surface, shift, 1, cosine, sine, 4, shadow);
    draw_pitch(surface, 0, 0, cosine, sine, 2, erase ? 0 : guide_ink);
    draw_line(surface, start, end, 2, roll_color, 1);
    draw_line(surface, start, end, 4, shadow, 1);
    draw_reference(surface, erase ? 0 : reference_ink);
}

struct LevelHistory {
    uint32_t *pixels;
    int16_t roll, pitch;
};

static volatile struct LevelHistory *level_history(uint32_t *pixels, int target)
{
#ifdef Z7_CACHED_ONLY
    volatile struct LevelHistory *slots = (volatile struct LevelHistory *)Z7_EVF_HISTORY;
    slots += target ? 4 : 0;
    volatile struct LevelHistory *available = 0;
    for (unsigned index = 0; index < 4; ++index) {
        if (slots[index].pixels == pixels)
            return &slots[index];
        if (!available && (!slots[index].pixels || slots[index].pitch < 0))
            available = &slots[index];
    }
    return available;
#else
#ifdef Z7_EVF_HISTORY
    if (target == 2) {
        volatile struct LevelHistory *history = (volatile struct LevelHistory *)Z7_EVF_HISTORY;
        volatile struct LevelHistory *slot = history;
        for (unsigned index = 0; index < 4; ++index) {
            if (history[index].pixels == pixels)
                return &history[index];
            if (!history[index].pixels || history[index].pitch < 0)
                slot = &history[index];
        }
        return slot;
    }
#else
    (void)pixels;
    (void)target;
#endif
    return 0;
#endif
}

static int clear_surface(struct Surface *surface, volatile struct LevelHistory *history)
{
#ifdef Z7_CACHED_ONLY
    if (!history)
        return 0;
    if (history->pixels == surface->pixels && history->pitch >= 0)
        draw_level(surface, history->roll, history->pitch, 1);
    history->pixels = surface->pixels;
#else
    if (!history)
        return erase_level(surface->pixels, surface->width * surface->height);
    if (history->pixels != surface->pixels) {
        if (history->pixels)
            surface->erased = erase_level(surface->pixels, surface->width * surface->height);
        history->pixels = surface->pixels;
    } else if (history->pitch >= 0) {
        draw_level(surface, history->roll, history->pitch, 1);
    }
#endif
    history->pitch = -1;
    return surface->erased;
}

static struct Surface level_surface(uint32_t *pixels, int target)
{
    int width = target ? EVF_WIDTH : WIDTH, height = target ? EVF_HEIGHT : HEIGHT;
    return (struct Surface){pixels, width, height, (width - WIDTH) / 2, (height - HEIGHT) / 2, 0};
}

/* The original callback clears its own rectangle and both axes. It may
 * already have drawn on a canvas before the card dispatcher went live. */
#ifdef Z7_CACHED_ONLY
static int defer_builtin(void)
{
    return (OUTPUT == 0 || OUTPUT == 2) && !MOVIE;
}

static void take_over(volatile struct LevelHistory *history, uint32_t *pixels,
                      void (*native_clear)(void) __attribute__((unused)))
{
    if (history && history->pixels != pixels) {
        native_clear();
        SYNC();
    }
}
#else
static int defer_builtin(void) { return 0; }
#endif

__attribute__((section(".text.clear")))
int clear_horizon(uint32_t unused __attribute__((unused)), void (*native_clear)(void) __attribute__((unused)))
{
    int target = horizon_target();
    if (target < 0)
        return defer_builtin();
    SYNC();
#ifdef Z7_CACHED_ONLY
    if (OUTPUT != (unsigned)target || MODE != (unsigned)target + 1 || (target == 2 && MOVIE))
        return 1;
#endif
    uint32_t *pixels = canvas(LCD_BUFFER);
    if (!pixels)
        return defer_builtin();
    struct Surface surface = level_surface(pixels, target);
    volatile struct LevelHistory *history = level_history(pixels, target);
#ifdef Z7_CACHED_ONLY
    take_over(history, pixels, native_clear);
#endif
    clear_surface(&surface, history);
#ifdef Z7_CACHED_ONLY
    publish_horizon(&surface);
#else
    PUBLISH(0);
#endif
    return 1;
}

__attribute__((section(".text.paint")))
int paint_horizon(uint32_t widget, void (*native_clear)(void) __attribute__((unused)))
{
    uint32_t controller = CONTROLLER;
    if (OUTPUT == 0 && widget != controller)
        return defer_builtin();
    int target = horizon_target();
    if (target < 0)
        return defer_builtin();
    unsigned page = DISP;
    if (page != 3 && page != HORIZON_ONLY) {
        DIRTY(controller, 0);
        return 1;
    }

    int32_t angles[3];
    READ_POSE(angles);
    int32_t pitch = selected_pitch(angles, READ_DIRECTION());
    int32_t roll = angles[0];
    int roll_valid = roll >= -360 * Q16 && roll <= 360 * Q16 && roll != -1;
    SYNC();
    if (MODE != (unsigned)target + 1 || OUTPUT != (unsigned)target || DISP != page)
        return 1;
    uint32_t *pixels = canvas(LCD_BUFFER);
    if (!pixels)
        return defer_builtin();
    struct Surface surface = level_surface(pixels, target);
    volatile struct LevelHistory *history = level_history(pixels, target);
#ifdef Z7_CACHED_ONLY
    take_over(history, pixels, native_clear);
    if (!history) {
        DIRTY(controller, 0);
        return 1;
    }
#endif
    int was_visible = clear_surface(&surface, history);
    if (roll_valid && pitch >= 0) {
        int folded = distance_from_axis(pitch, 180 * Q16);
        if (folded < 55 * Q16 || (was_visible && folded <= 60 * Q16)) {
            int roll_degrees = rounded_degrees(roll), pitch_degrees = rounded_degrees(pitch);
            draw_level(&surface, roll_degrees, pitch_degrees, 0);
            if (history) {
                history->roll = roll_degrees;
                history->pitch = pitch_degrees;
            }
        }
    }
#ifdef Z7_CACHED_ONLY
    publish_horizon(&surface);
#else
    PUBLISH(0);
#endif
    DIRTY(controller, 0);
    return 1;
}
#endif

#ifndef Z7_HORIZON_ONLY
/* BatteryCheckService returns the same 56-byte report used by Battery info. */
static int battery_percent(void)
{
    uint32_t report[14];
    READ_BATTERY(report);
    const uint8_t *state = (const uint8_t *)report;
    if (!report[0] || state[7] > 1 || state[4] == 0 || state[4] == 3 ||
        state[4] == 4 || state[4] == 5 || state[4] > 6)
        return -1;
    unsigned slot = state[7] * 6;
    if (state[9 + slot * 4] != 1 || report[6 + slot] > 100)
        return -1;
    return (int)report[6 + slot];
}

static void draw_battery(uint32_t *pixels, int x, int y, unsigned percent)
{
    enum { BODY_WIDTH = 56, ICON_WIDTH = 60, ICON_HEIGHT = 32,
           GLYPH_WIDTH = 11, GLYPH_HEIGHT = 19, GLYPH_GAP = 2 };
    /* Four coverage levels, from transparent space to full ink. */
    static const uint8_t coverage[] = { ['.'] = 1, ['+'] = 2, ['#'] = 3 };
    static const char glyphs[][GLYPH_HEIGHT][GLYPH_WIDTH + 1] = {
        { /* 0 */
            "           ",
            "   .###.   ",
            "  .#####.  ",
            "  ##+ +##  ",
            " .##   ##+ ",
            " +#+   +#+ ",
            " ##.   .## ",
            " ##     ##.",
            ".##     ##.",
            ".##     ##.",
            ".##     ##.",
            " ##     ##.",
            " ##.   .## ",
            " +#+   .## ",
            " .##   ##+ ",
            "  ##+ +##  ",
            "  .#####.  ",
            "   .###.   ",
            "     .     ",
        },
        { /* 1, with the short flag and no foot of the stock shooting readout. */
            "           ",
            "    +#+    ",
            "   +###    ",
            "  +####    ",
            " .##+##    ",
            "  ...##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .##    ",
            "    .++    ",
        },
        { /* 2 */
            "    ...    ",
            "  .#####.  ",
            " .#######. ",
            " ##+   +## ",
            " ##.    ## ",
            " ++     ## ",
            "       +## ",
            "      .##. ",
            "      ##+  ",
            "     ###   ",
            "    +##.   ",
            "   +##.    ",
            "  .##+     ",
            "  +#+      ",
            " .##.      ",
            " +#+       ",
            " ######### ",
            " ######### ",
            "  .......  ",
        },
        { /* 3 */
            "    ...    ",
            "  .#####.  ",
            " +#######. ",
            " ##+   +#+ ",
            "       .## ",
            "       .## ",
            "       +#+ ",
            "    ..+##. ",
            "   .####+  ",
            "   .#####. ",
            "      .##+ ",
            "       .## ",
            "        ##.",
            "        ##.",
            "       .## ",
            " ##+  .##+ ",
            " +#######  ",
            "  .####+   ",
            "     .     ",
        },
        { /* 4 */
            "           ",
            "      +#.  ",
            "      ##+  ",
            "     +##+  ",
            "    .###+  ",
            "    +###+  ",
            "   .####+  ",
            "   ##++#+  ",
            "  +## +#+  ",
            "  ##+ +#+  ",
            " +##  +#+  ",
            ".#########.",
            ".#########.",
            " .....+#+. ",
            "      +#+  ",
            "      +#+  ",
            "      +#+  ",
            "      +#.  ",
            "       .   ",
        },
        { /* 5 */
            "           ",
            " .#######+ ",
            " .#######+ ",
            " .#+       ",
            " +#+       ",
            " +#+       ",
            " +#+ .     ",
            " +#####+   ",
            " +#######  ",
            " .#+  .##+ ",
            "       .## ",
            "        ## ",
            "        ##.",
            "       .## ",
            "       .## ",
            " ##+. .##+ ",
            " +#######  ",
            "  .+###+   ",
            "           ",
        },
        { /* 6 */
            "     ..    ",
            "   .####+  ",
            "  .######+ ",
            "  +##  .+. ",
            " .##.      ",
            " +#+       ",
            " +#+       ",
            " ##+###+   ",
            " ########. ",
            " ###. .##+ ",
            " ##.   .## ",
            " ##     ##.",
            " ##.    ##.",
            " ##.    ##.",
            " +#+   .## ",
            " .##.  +#+ ",
            "  +##+###. ",
            "   +####.  ",
            "    ...    ",
        },
        { /* 7 */
            "           ",
            " ######### ",
            " ######### ",
            "  .....##+ ",
            "      .##. ",
            "      +#+  ",
            "      ##.  ",
            "     .##   ",
            "     +#+   ",
            "     ##.   ",
            "    .##    ",
            "    +#+    ",
            "    +#.    ",
            "    ##.    ",
            "   .##     ",
            "   .##     ",
            "   +#+     ",
            "   +#.     ",
            "    .      ",
        },
        { /* 8 */
            "     .     ",
            "   +###+   ",
            "  #######  ",
            " +##. .##+ ",
            " ##+   .## ",
            " ##.   .## ",
            " +#+   +## ",
            " .##+..##. ",
            "  +#####+  ",
            "  #######. ",
            " +##. .##+ ",
            " ##.   .##.",
            ".##     ##.",
            ".##     ##.",
            " ##.   .##.",
            " +##.  +#+ ",
            " .#######. ",
            "  .+####.  ",
            "    ...    ",
        },
        { /* 9 */
            "    ..     ",
            "  .+###+   ",
            "  ######+  ",
            " +##  .##. ",
            " ##.   +#+ ",
            ".##    .## ",
            ".##     ## ",
            ".##     ##.",
            " ##.   .##.",
            " +##. .### ",
            " .######## ",
            "  .+###### ",
            "     . +#+ ",
            "       ##+ ",
            "      .##. ",
            "  .   ##+  ",
            " +##+###   ",
            " .#####.   ",
            "   ...     ",
        },
        { /* % */
            "           ",
            "           ",
            " .##.   .. ",
            " ####  .#+ ",
            ".#..#. +#  ",
            ".#..#..#+  ",
            " #### +#   ",
            " .++..#+   ",
            "     +#    ",
            "    .#.    ",
            "    ##     ",
            "   .#..++. ",
            "   ## #### ",
            "  .#..#..#.",
            "  #+ .#..#.",
            " +#.  #### ",
            " .+   .##. ",
            "           ",
            "           ",
        },
    };
    uint8_t digits[4];
    unsigned count = 0;
    if (percent == 100)
        digits[count++] = 1;
    if (percent >= 10)
        digits[count++] = (percent / 10) % 10;
    digits[count++] = percent % 10;
    digits[count++] = 10;

    uint32_t ink = percent <= 20 ? 0xff3939f5u : 0xfff8f8f8u;
    const uint32_t background = 0xc0000000u;
    for (int dy = 0; dy < ICON_HEIGHT; ++dy) {
        uint32_t *row = pixels + (y + dy) * WIDTH + x;
        for (int dx = 0; dx < ICON_WIDTH; ++dx) {
            uint32_t color = 0;
            if (dx < BODY_WIDTH && dy >= 2 && dy < 30) {
                color = dx < 2 || dx >= BODY_WIDTH - 2 || dy < 4 || dy >= 28
                    ? ink : background;
            } else if (dx >= BODY_WIDTH && dy >= 11 && dy < 21) {
                color = ink;
            }
            row[dx] = color;
        }
    }

    /* Composite the glyph coverage over the translucent black body. */
    uint32_t shades[4] = {background, 0, 0, ink};
    for (unsigned shade = 1; shade < 3; ++shade) {
        unsigned opacity = 85 * shade;
        unsigned alpha = 192 + 21 * shade;
        uint32_t mixed = alpha << 24;
        for (unsigned shift = 0; shift < 24; shift += 8) {
            unsigned channel = (ink >> shift) & 0xff;
            mixed |= ((channel * opacity + alpha / 2) / alpha) << shift;
        }
        shades[shade] = mixed;
    }

    int text_width = (int)count * (GLYPH_WIDTH + GLYPH_GAP) - GLYPH_GAP;
    int left = x + (BODY_WIDTH - text_width) / 2;
    int top = y + (ICON_HEIGHT - GLYPH_HEIGHT) / 2;
    for (unsigned i = 0; i < count; ++i) {
        for (int row = 0; row < GLYPH_HEIGHT; ++row) {
            uint32_t *dest = pixels + (top + row) * WIDTH + left;
            for (int col = 0; col < GLYPH_WIDTH; ++col)
                dest[col] = shades[coverage[(unsigned char)glyphs[digits[i]][row][col]]];
        }
        left += GLYPH_WIDTH + GLYPH_GAP;
    }
}

__attribute__((section(".text.battery")))
int paint_battery(const uint32_t *image)
{
    /* The native monitor submits a shadow and a foreground for the same
       60x32 battery widget on the shooting HUD. Leave other jobs to Nikon. */
    unsigned page = DISP;
    if (OUTPUT != 0 || (page > 3 && page != HORIZON_ONLY) ||
        image[0] != 1 || image[1] != 7 ||
        image[5] != (32u << 16 | 60u) ||
        image[6] != (396u << 16 | 2u) || image[7] != (428u << 16 | 62u))
        return 0;
    uint32_t pass = image[8];
    if ((pass & 0xff) != 0xff)
        return 0;
    int percent = battery_percent();
    if (percent < 0)
        return 0;
    const uint16_t *size = SIZE(0);
    if (!size || size[0] != WIDTH || size[1] != HEIGHT)
        return 0;
    uint32_t *pixels = canvas(LCD_BUFFER);
    if (!pixels)
        return 0;
    if (pass != 0x000000ffu) {
        /* The submitting renderer already holds the graphics lock. */
        FLUSH_DRAW_QUEUE();
        draw_battery(pixels, 2, 396, (unsigned)percent);
        PUBLISH(0);
    }
    return 1;
}
#endif
