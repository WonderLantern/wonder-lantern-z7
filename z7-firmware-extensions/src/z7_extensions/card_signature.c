/* Fixed RSA-2048/SHA-256 verifier for the Z7 module ABI. */
#include <stddef.h>
#include <stdint.h>

enum {
    RSA_BYTES = 256,
    LIMBS = RSA_BYTES / 4,
    HEADER_BYTES = 64,
    MAX_PAYLOAD = 32768,
};

int matches_sha256(const uint8_t *data, size_t size, const uint8_t expected[32]);

static uint32_t little32(const uint8_t *p)
{
    return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void decode_rsa(uint32_t *words, const uint8_t *data)
{
    for (unsigned i = 0; i < LIMBS; ++i) {
        const uint8_t *p = data + RSA_BYTES - 4 * (i + 1);
        words[i] = ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16)
                 | ((uint32_t)p[2] << 8) | p[3];
    }
}

static int compare(const uint32_t *a, const uint32_t *b)
{
    for (unsigned i = LIMBS; i-- > 0;) {
        if (a[i] != b[i])
            return a[i] > b[i] ? 1 : -1;
    }
    return 0;
}

/* Both operands are already reduced. One conditional subtraction suffices. */
static void add_mod(uint32_t *sum, const uint32_t *value, const uint32_t *modulus)
{
    uint32_t carry = 0;
    for (unsigned i = 0; i < LIMBS; ++i) {
        uint64_t word = (uint64_t)sum[i] + value[i] + carry;
        sum[i] = (uint32_t)word;
        carry = (uint32_t)(word >> 32);
    }
    if (!carry && compare(sum, modulus) < 0)
        return;
    uint32_t borrow = 0;
    for (unsigned i = 0; i < LIMBS; ++i) {
        uint64_t word = (uint64_t)sum[i] - modulus[i] - borrow;
        sum[i] = (uint32_t)word;
        borrow = (uint32_t)(word >> 63);
    }
}

static void multiply_mod(uint32_t *result, const uint32_t *a, const uint32_t *b,
                         const uint32_t *modulus)
{
    uint32_t multiple[LIMBS];
    for (unsigned i = 0; i < LIMBS; ++i) {
        result[i] = 0;
        multiple[i] = a[i];
    }
    for (unsigned i = 0; i < LIMBS; ++i) {
        uint32_t digit = b[i];
        for (unsigned bit = 0; bit < 32; ++bit) {
            if (digit & 1)
                add_mod(result, multiple, modulus);
            digit >>= 1;
            add_mod(multiple, multiple, modulus);
        }
    }
}

static int rsa_matches(const uint8_t *data, uint32_t size, const uint8_t *public_key)
{
    uint32_t modulus[LIMBS], signature[LIMBS], accum[LIMBS], temp[LIMBS];
    decode_rsa(modulus, public_key);
    decode_rsa(signature, data + size);
    if (compare(signature, modulus) >= 0)
        return 0;

    /* e = 65537 = 2^16 + 1. These arrays never alias in multiply_mod. */
    for (unsigned i = 0; i < LIMBS; ++i)
        accum[i] = signature[i];
    for (unsigned i = 0; i < 8; ++i) {
        multiply_mod(temp, accum, accum, modulus);
        multiply_mod(accum, temp, temp, modulus);
    }
    multiply_mod(temp, accum, signature, modulus);

    uint8_t encoded[RSA_BYTES];
    for (unsigned i = 0; i < RSA_BYTES; ++i)
        encoded[RSA_BYTES - 1 - i] = (uint8_t)(temp[i / 4] >> (8 * (i % 4)));
    static const uint8_t sha256_der[] = {
        0x30, 0x31, 0x30, 0x0d, 0x06, 0x09, 0x60, 0x86,
        0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x01, 0x05,
        0x00, 0x04, 0x20,
    };
    const unsigned digest = RSA_BYTES - 32;
    const unsigned prefix = digest - sizeof(sha256_der);
    if (encoded[0] || encoded[1] != 1 || encoded[prefix - 1])
        return 0;
    for (unsigned i = 2; i < prefix - 1; ++i) {
        if (encoded[i] != 0xff)
            return 0;
    }
    for (unsigned i = 0; i < sizeof(sha256_der); ++i) {
        if (encoded[prefix + i] != sha256_der[i])
            return 0;
    }
    return matches_sha256(data, size, encoded + digest);
}

/* The loader supplies the expected ABI contract and dispatch-slot count. */
__attribute__((section(".text.check")))
int authorize_module(const uint8_t *data, uint32_t file_size, const uint8_t *public_key,
                     const uint8_t *contract)
{
    const unsigned code_offset = HEADER_BYTES + 64 * 4;
    if (file_size < code_offset + 4 + RSA_BYTES
        || file_size > HEADER_BYTES + MAX_PAYLOAD + RSA_BYTES)
        return 0;
    uint32_t signed_size = file_size - RSA_BYTES;
    uint32_t count = little32(data + 12);
    if (little32(data) != 0x5041375a || little32(data + 4) != (HEADER_BYTES << 16 | 3)
        || little32(data + 8) != signed_size - HEADER_BYTES
        || count != little32(contract + 32) || count > 64)
        return 0;
    for (unsigned i = 0; i < 32; ++i) {
        if (data[20 + i] != contract[i])
            return 0;
    }
    for (unsigned i = 52; i < HEADER_BYTES; ++i) {
        if (data[i])
            return 0;
    }
    uint32_t init = little32(data + 16);
    if ((init & 3) || init < code_offset || init > signed_size - 4)
        return 0;
    for (unsigned i = 0; i < 64; ++i) {
        uint32_t offset = little32(data + HEADER_BYTES + 4 * i);
        if (i >= count ? offset != 0 : ((offset & 3) || offset < code_offset
                                      || offset > signed_size - 4))
            return 0;
    }
    return rsa_matches(data, signed_size, public_key);
}
