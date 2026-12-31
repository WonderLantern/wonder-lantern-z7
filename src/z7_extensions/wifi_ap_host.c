/* Publish ARM926 AP routes from the Z7 card module. */
#include <stdint.h>

#define FW(address, type) ((type)(uintptr_t)((address) | 1u))
#define WORD(address) (*(volatile uint32_t *)(address))
#define clean FW(0x101e9f38, void (*)(const void *, unsigned))
#define allocate FW(0x1016fe38, void *(*)(unsigned, unsigned))
#define release FW(0x1016fe4a, void (*)(void *))
#define AP_TABLE 0xa10d64f0
#define STOCK_START 0xa1071743
#define STOCK_STOP 0xa1071995
#define STOCK_RADIO_STOP 0xa1071513

static int invalidate_routes(void)
{
    uint32_t request[4] = {AP_TABLE & ~31u, 32, 0, 0};
    return FW(0x10309d96, int (*)(unsigned, unsigned, void *, unsigned))(1, 0, request, 1);
}

__attribute__((used)) void publish_ap(uint32_t *storage, const uint8_t *code, unsigned enabled)
{
    uint32_t address = *storage;
    if (!address && !enabled)
        return;
    if (WORD(AP_TABLE - 8) != 2 || WORD(AP_TABLE) != 3 || WORD(AP_TABLE + 8) != 4)
        return;
    unsigned start = WORD(AP_TABLE + 4), stop = WORD(AP_TABLE + 12);
    unsigned radio_stop = WORD(AP_TABLE - 4);
    int original = start == STOCK_START && stop == STOCK_STOP && radio_stop == STOCK_RADIO_STOP;
    if (!original && (!address || start != ((address + AP_ENTRY) | 1u) ||
                                   stop != ((address + STOP_ENTRY) | 1u) ||
                                   radio_stop != ((address + RADIO_STOP_ENTRY) | 1u)))
        return;
    if (!address) {
        void *raw = allocate(AUX_SIZE + 63u, 0);
        if (!raw)
            return;
        address = ((uint32_t)(uintptr_t)raw + 63u) & ~63u;
        if (address < 0xa2a50000 || address > 0xa9200000 - AUX_SIZE) {
            release(raw);
            return;
        }
        for (unsigned i = 0; i < AUX_SIZE; ++i)
            ((volatile uint8_t *)address)[i] = code[i];
        clean((void *)address, AUX_SIZE);
        /* A callback may already hold this pointer after publication. */
        *storage = address;
    }
    if (original && enabled) {
        WORD(address) = 0;
        clean((void *)address, 4);
        /* The wireless CPU can reload the stock table independently. A
           snapshot from the previous radio lifetime must not be restored. */
        WORD(address + 64) = 0;
        clean((void *)(address + 64), 4);
        WORD(AP_TABLE + 4) = (address + AP_ENTRY) | 1u;
        WORD(AP_TABLE + 12) = (address + STOP_ENTRY) | 1u;
        WORD(AP_TABLE - 4) = (address + RADIO_STOP_ENTRY) | 1u;
        __asm__ volatile("dsb sy" ::: "memory");
        if (invalidate_routes()) {
            WORD(AP_TABLE + 4) = STOCK_START;
            WORD(AP_TABLE + 12) = STOCK_STOP;
            WORD(AP_TABLE - 4) = STOCK_RADIO_STOP;
            __asm__ volatile("dsb sy" ::: "memory");
            invalidate_routes();
            return;
        }
    }
    WORD(address) = enabled;
    clean((void *)address, 4);
}
