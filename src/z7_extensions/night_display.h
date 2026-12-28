/* ABI 7 display filters. Called from card entry stubs, never installed in ROM. */
#include "starlight_filter.h"

#define RED_NIGHT SETTINGS[Z7_WIFI_5GHZ_SLOT + 1]
#define STARLIGHT SETTINGS[Z7_WIFI_5GHZ_SLOT + 2]
#define REMOVED SETTINGS[28]
#define LCD_TRIGGER (*(volatile uint32_t *)0x20145200)
#define LCD_TABLE (*(volatile uint32_t *)0x20145510)

typedef int (*GammaWrite)(const uint32_t *, unsigned, const uint16_t *,
                          const uint16_t *, const uint16_t *);
typedef void (*GammaCompute)(uint16_t *, uint16_t *, uint16_t *);
#define STOCK_GAMMA FW(GammaWrite, Z7_GAMMA_ORIGINAL)

static int lcd_context(const uint32_t *ctx)
{
    return ctx && ctx[1] == 0x4000 && ctx[2] == 0x10000;
}

/* Also cover native re-uploads after a display transition. */
int night_gamma(const uint32_t *ctx, unsigned bank, const uint16_t *red,
                const uint16_t *green, const uint16_t *blue)
{
    static const uint16_t zero[34] = {0};
    if (!REMOVED && lcd_context(ctx))
        green = blue = zero;
    return STOCK_GAMMA(ctx, bank, red, green, blue);
}

static void refresh_lcd(unsigned enabled)
{
    const uint32_t *ctx = *(const uint32_t *volatile *)0xa180a578;
    if (!lcd_context(ctx) || !(LCD_TRIGGER & 1))
        return;
    uint16_t rgb[3][34];
    FW(GammaCompute, 0x1023b232)(rgb[0], rgb[1], rgb[2]);
    unsigned ctl = LCD_TABLE, bank = 1 ^ ((ctl >> 16) & 1);
    int result = (enabled ? night_gamma : STOCK_GAMMA)(ctx, bank, rgb[0], rgb[1], rgb[2]);
    if (!result) {
        LCD_TABLE = (ctl & ~4u) | (bank << 2) | 2;
        __asm__ volatile("dsb sy" ::: "memory");
    }
}

void config_save(void);

void night_set_red(unsigned value)
{
    if (REMOVED || RED_NIGHT == value)
        return;
    RED_NIGHT = value;
    refresh_lcd(value);
    config_save();
}

void night_detach(void)
{
    if (RED_NIGHT)
        refresh_lcd(0);
}

struct night_ram {
    struct starlight_scratch buffers[2];
    unsigned next;
};
_Static_assert(sizeof(struct night_ram) == 1268, "night RAM allocation mismatch");

const uint32_t *night_upload(uint32_t handle, const uint32_t *root, uint32_t caller)
{
    /* Only the five BL sites in the serial color worker A own these buffers. */
    if (REMOVED || (caller != 0x100d6187 && caller != 0x100d619d &&
                    caller != 0x100d61af && caller != 0x100d61f7 && caller != 0x100d6207))
        return root;
    struct night_ram *ram = (struct night_ram *)Z7_NIGHT_RAM;
    struct starlight_scratch *scratch = &ram->buffers[ram->next];
    const uint32_t *copy = z7_starlight_prepare(root, handle, STARLIGHT, scratch);
    if (copy != root) {
        FW(void (*)(const void *, unsigned), 0x101e9f38)(scratch, sizeof(*scratch));
        ram->next ^= 1;
    }
    return copy;
}
