/* LCD register layout and switch addresses from the original Z7 screenshot
 * research by tylermcm (plugins/screenshot.h).
 * Check the active route and the image plane, not the GUI canvas size. */
#define HOLD_WORD(a) (*(volatile uint32_t *)(uintptr_t)(a))
#define LCD_REG(off) HOLD_WORD(0x20140000u + controller + (off))
_Static_assert(Z7_FRAME_BYTES == (Z7_HOLD_EVF ? 1280u*960 : 1024u*682) * 3 / 2,
               "snapshot allocation");

typedef struct {
    uint32_t phase, bank, y, uv, y_bytes, output;
} HoldState;

static int hold_memory(uint32_t addr, uint32_t size, int destination)
{
    if (addr & 63) return 0;
    /* The camera's preview pool descriptor at 0x11524ca8 covers four slots. */
    if (destination) {
        if (addr < 0xa2a50000u || addr > 0xa9200000u - size) return 0;
    } else if (addr < 0xdc55a800u || addr > 0xdcc6a800u - size) return 0;
    for (uint32_t s = addr >> 20; s <= (addr + size - 1) >> 20; ++s) {
        uint32_t flags = HOLD_WORD(0xa2a04000u + 4*s) ^ (s << 20);
        if (flags != 0x14422 && flags != 0x14426) return 0;
    }
    return 1;
}

static uint32_t hold_geometry(uint32_t controller, uint32_t output)
{
    uint32_t pages = HOLD_WORD(0xa181f91c);
    if (pages && ((pages & 3) || pages < 0xa0000000 || pages > 0xaffffff0 ||
                  HOLD_WORD(pages + 8))) return 0;
    if (REMOVED || !HOLD_WORD(0xa18b89e4) || *(volatile uint8_t *)0xa201d510 ||
        (HOLD_WORD(0xa1821394) & 7) != output) return 0;
    if (output == 4 && Z7_HOLD_EVF) {
        /* Only follow Nikon's current image driver. Do not infer the EVF
         * controller from the panel IRQ or redirect the HDMI plane. */
        uint32_t driver = HOLD_WORD(0xa180a578);
        if (*(volatile uint8_t *)0xa180a568 != 1 || HOLD_WORD(0xa181c764) != 4 ||
            (driver != 0xa1801234 && driver != 0xa1801250) ||
            HOLD_WORD(driver + 4) != controller) return 0;
    } else if (output != 1 || controller != 0x4000) return 0;
    if (!(LCD_REG(0x1200) & 1) || LCD_REG(0x110) != 1 || LCD_REG(0x200) != 0x300004)
        return 0;
    uint32_t shape = LCD_REG(0x204), width = shape & 0xffffu, height = shape >> 16;
    if (LCD_REG(0x240) != width || LCD_REG(0x250) != width) return 0;
    if (width == 1024 && height == 682) return width * height;
    if (Z7_HOLD_EVF && output == 4 && width == 1280 && height == 960) return width * height;
    return 0;
}

static void hold_copy(uint32_t dst, uint32_t src, uint32_t n)
{
    /* DMA source and private destination are whole 64-byte lines. */
    for (uint32_t i = 0; i < n; i += 64)
        __asm__ volatile("mcr p15,0,%0,c7,c6,1" :: "r"(src+i) : "memory");
    __asm__ volatile("dsb sy" ::: "memory");
    for (uint32_t i = 0; i < n; i += 4)
        HOLD_WORD(dst+i) = HOLD_WORD(src+i);
}

/* A mark covers whole NV12 2x2 cells so neutral chroma cannot bleed
 * into surrounding pixels. Only the private snapshot is writable here. */
static void hold_bar(uint32_t frame, uint32_t y_bytes, uint32_t stride,
                     uint32_t x, uint32_t y, uint32_t w, uint32_t h)
{
    for (uint32_t row = y; row < y+h; row += 2) {
        uint16_t *luma = (uint16_t *)(uintptr_t)(frame + row*stride + x);
        uint16_t *uv = (uint16_t *)(uintptr_t)(frame + y_bytes + row/2*stride + x);
        for (uint32_t i = 0; i < w/2; ++i) {
            luma[i] = luma[i + stride/2] = 0x1010;
            uv[i] = 0x8080;
        }
    }
}

static void hold_marks(uint32_t frame, uint32_t y_bytes)
{
    /* Equal-length bars centred along the four sides. Round the start
     * down to an even row for the 682-line rear preview. */
    uint32_t large = y_bytes == 1280u * 960;
    uint32_t width = large ? 1280 : 1024, height = large ? 960 : 682;
    uint32_t length = large ? 352 : 272, inset = large ? 10 : 8;
    uint32_t thick = large ? 8 : 6;
    uint32_t x = (width-length)/2, y = ((height-length)/2) & ~1u;
    hold_bar(frame, y_bytes, width, x, inset, length, thick);
    hold_bar(frame, y_bytes, width, x, height-inset-thick, length, thick);
    hold_bar(frame, y_bytes, width, inset, y, thick, length);
    hold_bar(frame, y_bytes, width, width-inset-thick, y, thick, length);
}

static void hold_publish(uint32_t dst, uint32_t n)
{
    for (uint32_t i = 0; i < n; i += 64)
        __asm__ volatile("mcr p15,0,%0,c7,c10,1" :: "r"(dst+i) : "memory");
    __asm__ volatile("dsb sy" ::: "memory");
}

/* 0 = image plane off, 1 = on, 2 = new bank/format. Never wait for a
 * concurrent display callback. A callback during the copy cancels it. */
uint32_t frame_hold(uint32_t command, uint32_t controller)
{
    volatile HoldState *s = (volatile HoldState *)Z7_HOLD_STATE;
    uint32_t copy = HOLD_WORD(Z7_ACTIVE_IMAGE) + Z7_FRAME_OFFSET;
    uint32_t phase = __atomic_load_n(&s->phase, __ATOMIC_ACQUIRE);
    /* One shared copy. Only its owner may cancel or restore it. */
    uint32_t copying = controller | 1, held = controller | 2;
    if (phase == copying && __atomic_compare_exchange_n(&s->phase, &phase, 3, 0,
                                                   __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
        return command;
    if (phase == held) {
        uint32_t y_bytes = s->y_bytes;
        uint32_t off = 4 * s->bank;
        if (!command && hold_geometry(controller, s->output) == y_bytes && ((LCD_REG(0x260) >> 8) & 3) == s->bank &&
            LCD_REG(0x210+off) == copy && LCD_REG(0x220+off) == copy+y_bytes) return 1;
        /* Do not overwrite a newer address supplied by the native driver. */
        if (LCD_REG(0x210+off) == copy) LCD_REG(0x210+off) = s->y;
        if (LCD_REG(0x220+off) == copy+y_bytes) LCD_REG(0x220+off) = s->uv;
        __asm__ volatile("dsb sy" ::: "memory");
        __atomic_store_n(&s->phase, 0, __ATOMIC_RELEASE);
        return command;
    }
    if (command || phase) return command;
    uint32_t output = HOLD_WORD(0xa1821394) & 7;
    uint32_t y_bytes = hold_geometry(controller, output);
    if (!y_bytes) return 0;
    uint32_t bank = (LCD_REG(0x260) >> 8) & 3, off = 4 * bank;
    uint32_t y = LCD_REG(0x210+off), uv = LCD_REG(0x220+off);
    if (!hold_memory(y, y_bytes, 0) || !hold_memory(uv, y_bytes/2, 0) ||
        !hold_memory(copy, Z7_FRAME_BYTES, 1) ||
        (y < copy+Z7_FRAME_BYTES && copy < y+y_bytes) ||
        (uv < copy+Z7_FRAME_BYTES && copy < uv+y_bytes/2) ||
        (y < uv+y_bytes/2 && uv < y+y_bytes)) return 0;
    if (!__atomic_compare_exchange_n(&s->phase, &phase, copying, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
        return 0;
    hold_copy(copy, y, y_bytes);
    hold_copy(copy+y_bytes, uv, y_bytes/2);
    hold_marks(copy, y_bytes);
    hold_publish(copy, y_bytes + y_bytes/2);
    if (hold_geometry(controller, output) != y_bytes || ((LCD_REG(0x260) >> 8) & 3) != bank ||
        LCD_REG(0x210+off) != y || LCD_REG(0x220+off) != uv || s->phase != copying) {
        __atomic_store_n(&s->phase, 0, __ATOMIC_RELEASE);
        return 0;
    }
    s->output = output;
    s->y_bytes = y_bytes;
    s->bank = bank;
    s->y = y;
    s->uv = uv;
    LCD_REG(0x210+off) = copy;
    LCD_REG(0x220+off) = copy+y_bytes;
    __asm__ volatile("dsb sy" ::: "memory");
    phase = copying;
    if (__atomic_compare_exchange_n(&s->phase, &phase, held, 0, __ATOMIC_RELEASE, __ATOMIC_RELAXED))
        return 1;
    /* A bank change interrupted publication. Leave newly submitted addresses alone. */
    if (LCD_REG(0x210+off) == copy) LCD_REG(0x210+off) = y;
    if (LCD_REG(0x220+off) == copy+y_bytes) LCD_REG(0x220+off) = uv;
    __asm__ volatile("dsb sy" ::: "memory");
    __atomic_store_n(&s->phase, 0, __ATOMIC_RELEASE);
    return 0;
}
#undef HOLD_WORD
#undef LCD_REG
