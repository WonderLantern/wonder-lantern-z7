/* Check the card format, loader contract, and file integrity before dispatch. */
#include <stddef.h>
#include <stdint.h>

enum {
    HEADER_BYTES = 64,
    DIGEST_BYTES = 32,
    SLOTS = 64,
    MAX_PAYLOAD = 32768,
    CODE_OFFSET = HEADER_BYTES + SLOTS * 4,
};

int matches_sha256(const uint8_t *data, size_t size, const uint8_t expected[32]);

static uint32_t little32(const uint8_t *p)
{
    return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

__attribute__((section(".text.check")))
int check_module(const uint8_t *data, uint32_t file_size, const uint8_t *contract)
{
    if (file_size < CODE_OFFSET + 4 + DIGEST_BYTES
        || file_size > HEADER_BYTES + MAX_PAYLOAD + DIGEST_BYTES)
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
