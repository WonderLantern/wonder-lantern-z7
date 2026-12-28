/* SPDX-License-Identifier: MIT
 * Z7 C 3.80 photo-live RGB filter shared with the ARM replay.
 * The shoulder and live worker layout are documented in tylermcm's lv_boost.h.
 */
#include <stdint.h>

enum { ROOT_WORDS = 53, RGB_SLOTS = 6, NODE_COUNT = 65, TABLE_WORDS = 66 };

struct starlight_scratch {
    uint32_t root[ROOT_WORDS];
    uint32_t pointers[RGB_SLOTS];
    uint16_t rgb[3][TABLE_WORDS];
};

static int camera_ram(uint32_t address, uint32_t size)
{
    return (address & 3u) == 0 && address >= 0xa0000000u &&
           address < 0xb0000000u && size <= 0xb0000000u - address;
}

static uint16_t shoulder_knot(unsigned index)
{
    unsigned value = index == 64 ? 4095 : index * 64;
    unsigned divisor = 4095 + 3 * value;
    return (4095 * 4 * value + divisor / 2) / divisor;
}

/* Scratch belongs to the caller until the original uploader consumes it.
 * The enable flag is supplied by the caller. This filter installs no hooks. */
const uint32_t *z7_starlight_prepare(const uint32_t *root, uint32_t handle, int enabled,
                                    struct starlight_scratch *scratch)
{
    const volatile uint32_t *handles = (const volatile uint32_t *)0xa180b698u;
    const volatile uint8_t *movie_mode = (const volatile uint8_t *)0xa201d510u;
    if (!enabled || *movie_mode || !handle || handle != handles[0] || handle == handles[1] ||
        !camera_ram((uint32_t)(uintptr_t)root, sizeof(scratch->root)))
        return root;

    uint32_t matrix = root[21];
    uint32_t table = root[25];
    if (!camera_ram(matrix, 176) || *(const uint8_t *)(uintptr_t)(matrix + 0x3a) != 1 ||
        !camera_ram(table, sizeof(scratch->pointers)))
        return root;

    const uint32_t *pointers = (const uint32_t *)(uintptr_t)table;
    for (unsigned channel = 0; channel < 3; ++channel) {
        uint32_t address = pointers[2 * channel + 1];
        if (pointers[2 * channel] || !camera_ram(address, sizeof(scratch->rgb[channel])))
            return root;
        const uint16_t *nodes = (const uint16_t *)(uintptr_t)address;
        for (unsigned node = 0; node < NODE_COUNT; ++node)
            if (nodes[node] > 4095)
                return root;
    }

    uint16_t knots[NODE_COUNT];
    for (unsigned index = 0; index < NODE_COUNT; ++index)
        knots[index] = shoulder_knot(index);

    for (unsigned word = 0; word < ROOT_WORDS; ++word)
        scratch->root[word] = root[word];
    for (unsigned channel = 0; channel < 3; ++channel) {
        unsigned slot = 2 * channel + 1;
        const uint16_t *nodes = (const uint16_t *)(uintptr_t)pointers[slot];
        for (unsigned node = 0; node < NODE_COUNT; ++node) {
            unsigned value = nodes[node];
            unsigned index = value >> 6;
            unsigned fraction = value & 63u;
            unsigned difference = knots[index + 1] - knots[index];
            scratch->rgb[channel][node] = knots[index] + ((difference * fraction + 32) >> 6);
        }
        scratch->rgb[channel][NODE_COUNT] = nodes[NODE_COUNT];
        scratch->pointers[slot - 1] = 0;
        scratch->pointers[slot] = (uint32_t)(uintptr_t)scratch->rgb[channel];
    }
    scratch->root[25] = (uint32_t)(uintptr_t)scratch->pointers;
    return scratch->root;
}
