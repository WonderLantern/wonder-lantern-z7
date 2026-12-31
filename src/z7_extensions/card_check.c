/* Check the card format, loader contract, and file integrity before dispatch. */
#include <stddef.h>
#include <stdint.h>

#ifndef CARD_SLOTS
#define CARD_SLOTS 64
#define CARD_MAX_FILE (64 + 32768 + 32)
#endif

enum {
    HEADER_BYTES = 64,
    DIGEST_BYTES = 32,
    SLOTS = CARD_SLOTS,
    CODE_OFFSET = HEADER_BYTES + SLOTS * 4,
};

int matches_sha256(const uint8_t *data, size_t size, const uint8_t expected[32]);

static uint32_t little32(const uint8_t *p)
{
    return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

#if CARD_ABI >= 6
static void store16(uint8_t *p, uint32_t value)
{
    p[0] = value;
    p[1] = value >> 8;
}

#if CARD_ABI >= 7
static uint32_t movt_high(uint32_t value)
{
    return (value & 15) << 12 | (value & 0x400) << 1 |
           ((value >> 16) & 0x7000) >> 4 | ((value >> 16) & 255);
}
#endif

static int check_relocations(const uint8_t *data, uint32_t end, uint32_t size)
{
    enum { LINK_BASE = 0xA9700000u };
    if ((end & 3) || (size - end) % 4 || (size - end) / 4 != little32(data + 52))
        return 0;
    uint32_t previous_end = CODE_OFFSET;
    for (uint32_t pos = end; pos < size; pos += 4) {
        uint32_t fixup = little32(data + pos);
        uint32_t offset = fixup & 0x7fffffffu;
        if ((offset & 1) || offset < previous_end || offset > end - 4)
            return 0;
        uint32_t value = little32(data + offset);
        if (fixup >> 31) {
#if CARD_ABI >= 7
            uint32_t page = movt_high(value) - (LINK_BASE >> 16);
            if ((value & 0x8000fbf0u) != 0xf2c0 ||
                page > ((CARD_DISPLAY_STATE + CARD_DISPLAY_STATE_BYTES - 1) >> 16))
                return 0;
#else
            uint32_t first = value & 0xffff, second = value >> 16;
            uint32_t immediate = (first & 15) << 12 | (first & 0x400) << 1 |
                                 (second & 0x7000) >> 4 | (second & 255);
            if ((value & 0x8000fbf0u) != 0xf2c0 || immediate != LINK_BASE >> 16)
                return 0;
#endif
        } else if (value - LINK_BASE >= end &&
                   value - LINK_BASE - CARD_DISPLAY_STATE >= CARD_DISPLAY_STATE_BYTES) {
            return 0;
        }
        previous_end = offset + 4;
    }
    return 1;
}

void move_module(uint8_t *dest, const uint8_t *source, uint32_t size)
{
    uint32_t end = HEADER_BYTES + little32(source + 8);
    for (uint32_t i = 0; i < end; ++i)
        dest[i] = source[i];
    for (uint32_t i = 0; i < CARD_DISPLAY_STATE_BYTES; ++i)
        dest[CARD_DISPLAY_STATE + i] = 0;
    uint32_t address = (uintptr_t)dest;
    uint32_t high = address >> 16;
    for (uint32_t pos = end; pos < size - DIGEST_BYTES; pos += 4) {
        uint32_t fixup = little32(source + pos);
        uint8_t *entry = dest + (fixup & 0x7fffffffu);
        uint32_t value = little32(entry);
        if (fixup >> 31) {
#if CARD_ABI >= 7
            uint32_t page = high + movt_high(value) - 0xa970u;
            store16(entry, (value & 0xfbf0) | (page >> 12) | ((page >> 1) & 0x400));
            store16(entry + 2, ((value >> 16) & 0x8f00) | ((page << 4) & 0x7000) | (page & 255));
#else
            store16(entry, (value & 0xfbf0) | (high >> 12) | ((high >> 1) & 0x400));
            store16(entry + 2, ((value >> 16) & 0x8f00) | ((high << 4) & 0x7000) | (high & 255));
#endif
        } else {
            value += address - 0xA9700000u;
            store16(entry, value);
            store16(entry + 2, value >> 16);
        }
    }
}
#endif

#if CARD_ABI >= 6
__attribute__((section(".text.check")))
int check_module(const uint8_t *data, uint32_t file_size, const uint8_t *contract)
{
    if (file_size < CODE_OFFSET + 4 + DIGEST_BYTES
        || file_size > CARD_MAX_FILE)
        return 0;
    uint32_t size = file_size - DIGEST_BYTES;
    uint32_t count = little32(data + 12);
    uint32_t payload = little32(data + 8);
    if (payload < CODE_OFFSET + 4 - HEADER_BYTES || payload > size - HEADER_BYTES)
        return 0;
    uint32_t end = HEADER_BYTES + payload;
#if CARD_MAX_FILE > CARD_DISPLAY_STATE
    /* A larger staging file can include more fixups. Only the image prefix
     * is copied into the ABI's existing runtime image and display layout. */
    if (end > CARD_DISPLAY_STATE)
        return 0;
#endif
    if (little32(data) != 0x5041375a || little32(data + 4) != (HEADER_BYTES << 16 | CARD_ABI)
        || count != little32(contract + DIGEST_BYTES) || count > SLOTS)
        return 0;
    for (unsigned i = 0; i < DIGEST_BYTES; ++i) {
        if (data[20 + i] != contract[i])
            return 0;
    }
    if (!check_relocations(data, end, size))
        return 0;
    for (unsigned i = 56; i < HEADER_BYTES; ++i) {
        if (data[i])
            return 0;
    }
    uint32_t init = little32(data + 16);
    if ((init & 3) || init < CODE_OFFSET || init > end - 4)
        return 0;
    for (unsigned i = 0; i < SLOTS; ++i) {
        uint32_t offset = little32(data + HEADER_BYTES + 4 * i);
        if (i >= count ? offset != 0 : ((offset & 3) || offset < CODE_OFFSET || offset > end - 4))
            return 0;
    }
    return matches_sha256(data, size, data + size);
}
#else
__attribute__((section(".text.check")))
int check_module(const uint8_t *data, uint32_t file_size, const uint8_t *contract)
{
    if (file_size < CODE_OFFSET + 4 + DIGEST_BYTES
        || file_size > CARD_MAX_FILE)
        return 0;
    uint32_t size = file_size - DIGEST_BYTES;
    uint32_t count = little32(data + 12);
    if (little32(data) != 0x5041375a || little32(data + 4) != (HEADER_BYTES << 16 | CARD_ABI)
        || little32(data + 8) != size - HEADER_BYTES
        || count != little32(contract + DIGEST_BYTES) || count > SLOTS)
        return 0;
    for (unsigned i = 0; i < DIGEST_BYTES; ++i) {
        if (data[20 + i] != contract[i])
            return 0;
    }
    for (unsigned i = 52; i < HEADER_BYTES; ++i) {
        if (data[i])
            return 0;
    }
    uint32_t init = little32(data + 16);
    if ((init & 3) || init < CODE_OFFSET || init > size - 4)
        return 0;
    for (unsigned i = 0; i < SLOTS; ++i) {
        uint32_t offset = little32(data + HEADER_BYTES + 4 * i);
        if (i >= count ? offset != 0 : ((offset & 3) || offset < CODE_OFFSET || offset > size - 4))
            return 0;
    }
    return matches_sha256(data, size, data + size);
}
#endif
