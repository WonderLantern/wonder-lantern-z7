/* LCD register layout and switch addresses from the original Z7 screenshot
 * research by tylermcm (plugins/screenshot.h).
 * Check the active route and the image plane, not the GUI canvas size. */
#define HOLD_WORD(a) (*(volatile uint32_t *)(uintptr_t)(a))
#define LCD_REG(off) HOLD_WORD(0x20140000u + controller + (off))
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

static void hold_publish(uint32_t dst, uint32_t n)
{
    for (uint32_t i = 0; i < n; i += 64)
        __asm__ volatile("mcr p15,0,%0,c7,c10,1" :: "r"(dst+i) : "memory");
    __asm__ volatile("dsb sy" ::: "memory");
}

