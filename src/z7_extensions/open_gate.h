// SPDX-License-Identifier: MIT
// Adapted from JKWTCN's Z7II Extensions movie_open_gate (2026).
// C 3.80 diagnostic path. Only the card's private copies are writable.
#include <stdint.h>

struct og_path {
    uint32_t front[94];
    uint16_t scaler[74];
};

struct og_shadow {
    uint32_t paths, version, matches, mode, packet_bytes;
    struct og_path view, movie;
    uint8_t packets[0x220];
    uint16_t readout[4], sync[5];
};

static int og_receiver(struct og_path *dst, unsigned type, unsigned width,
                       unsigned height, unsigned expanded)
{
    typedef const void *(*lookup)(unsigned, unsigned);
    const uint32_t *front = ((lookup)0x100fc0f7)(type, 4);
    const uint16_t *scaler = ((lookup)0x100fc121)(type, 4);
    if (!front || !scaler || front[0] != 1556 || front[1] != 2760 ||
        scaler[11] != 1556 || scaler[13] != width || scaler[54] != height)
        return 0;
    for (unsigned i = 0; i < 94; ++i) dst->front[i] = front[i];
    for (unsigned i = 0; i < 74; ++i) dst->scaler[i] = scaler[i];
    dst->front[0] = dst->scaler[11] = 1840;
    dst->scaler[54] = expanded;
    return 1;
}

// Selector 2 at 1011b42e. Test the source plugin's packet format before
// interpreting any field. The native sender at 10122982 stops on zero.
static unsigned og_lengths(const uint16_t *length)
{
    if (length[0] != 8 || length[1] != 17 || length[92]) return 0;
    unsigned total = 0;
    for (unsigned i = 0; i < 92; ++i) {
        if (length[i] < 4 || length[i] > 192) return 0;
        total += length[i];
    }
    return total <= 0x220 ? total : 0;
}

static int og_candidate(struct og_shadow *out, const uint8_t *bank, unsigned mode)
{
    // 1011b2f2, 1011d6b0 and 1011c3fa for modes 3..11, context+84 == 0.
    const uint8_t *modes = (const void *)0x11b6a4b8;
    const uint8_t *sync_rows = (const void *)0x11b6a607;
    unsigned index = modes[2*13 + mode - 1];
    if (index != mode - 1 || sync_rows[2*mode+3] != 2*mode+3) return 0;
    const uint8_t *packet = bank + 0xbf3b0 + index * 0x220 + 8;
    const uint16_t *readout = (const void *)(bank + 0x4a60 + (2*mode-1)*64);
    const uint16_t *sync = (const void *)(bank + 0xf50 + (2*mode+3)*80 + 0x12);
    static const uint8_t expected[] = {
        0x81,0,7,2,0,1,0xc6,1,0x14,6,0x10,0,0,0x0a,0,0
    };
    if (readout[0] != 20 || readout[1] != 16 || readout[2] != 2760 ||
        readout[3] != 1556 || sync[0] != 2780 || sync[1] != 2760 ||
        sync[2] != 20 || sync[3] != 146 || sync[4] != 1556) return 0;
    for (unsigned i = 0; i < sizeof(expected); ++i)
        if (packet[i] != expected[i]) return 0;
    if (out) {
        out->mode = mode;
        const uint8_t *start = packet - 8;
        for (unsigned i = 0; i < out->packet_bytes; ++i) out->packets[i] = start[i];
        uint8_t *window = out->packets + 8;
        for (unsigned i = 0; i < 4; ++i) out->readout[i] = readout[i];
        for (unsigned i = 0; i < 5; ++i) out->sync[i] = sync[i];
        window[6] = 28;
        window[7] = 0;
        window[8] = (uint8_t)1840;
        window[9] = 1840 >> 8;
        out->readout[3] = out->sync[4] = 1840;
    }
    return 1;
}

void og_prepare(void)
{
    struct og_shadow *out = (void *)Z7_OG_SHADOW;
    _Static_assert(sizeof(*out) == 1632, "Open Gate shadow layout");
    out->version = out->matches = out->mode = out->packet_bytes = 0;
    out->paths = og_receiver(&out->view, 5, 1380, 778, 920);
    out->paths |= og_receiver(&out->movie, 9, 2070, 1166, 1380) << 1;
    // Only accept the observed Z7 bank 0x38 mapping. No peripheral access.
    const uint8_t *bank = *(const uint8_t *volatile *)0xa18fa724;
    if (out->paths != 3 || (uintptr_t)bank != 0xa97080c0) return;
    out->version = (bank[0xbe014] << 4) | (bank[0xbe015] >> 4);
    if (out->version != 0x47) return;
    out->packet_bytes = og_lengths((const void *)(bank + 0xc13b0));
    if (!out->packet_bytes) return;
    unsigned selected = 0;
    for (unsigned mode = 3; mode <= 11; ++mode) {
        if (og_candidate(0, bank, mode)) {
            ++out->matches;
            selected = mode;
        }
    }
    if (out->matches == 1) og_candidate(out, bank, selected);
}

// Replay entry points only. The caller supplies private copies, never the
// active graph. Layout verified against the C 3.80 builder at 10127dda.
struct og_isp {
    uint8_t prefix[24];
    uint16_t format, pitch, uv_pitch, width, height, width2, height2, x, y, pad;
    uint32_t luma, chroma, crop;
    uint16_t left, top, crop_width, crop_height;
    uint32_t reference;
    uint16_t ref_width, ref_height;
};
_Static_assert(__builtin_offsetof(struct og_isp, ref_height) == 0x46, "ISP layout");

int og_expand_isp(struct og_isp *d, unsigned available)
{
    int movie = d->width == 2058;
    unsigned width = movie ? 2058 : 1372, pitch = movie ? 2064 : 1376;
    unsigned stock = movie ? 1158 : 770, rows = movie ? 1372 : 912;
    unsigned bytes = 2 * pitch * rows;
    if (d->format != 2 || d->pitch != pitch || d->uv_pitch != pitch ||
        d->width != width || d->width2 != width || d->height != stock ||
        d->height2 != stock || d->crop != 1 || d->crop_width != width ||
        d->crop_height != stock - (movie ? 2 : 0) ||
        !d->luma || (d->luma & 511) || d->luma > UINT32_MAX - bytes ||
        available < bytes || d->chroma != d->luma + stock * pitch)
        return 0;
    if (!movie) {
        if (d->reference != 1 || d->ref_width != 1920 || d->ref_height != 1080) return 0;
        d->ref_height = 1280;
    }
    d->height = d->height2 = rows;
    d->crop_height = rows - (movie ? 2 : 0);
    d->chroma = d->luma + rows * pitch;
    return 1;
}

// Z7II live_set_crop format. Verify with a Z7 encoder capture before binding.
struct og_avc {
    uint16_t reserved, pitch, rows;
    uint8_t payload[90], profile, level, pad[2];
    uint32_t cropping;
    uint16_t left, right, top, bottom;
};
_Static_assert(sizeof(struct og_avc) == 0x70, "AVC layout");

int og_crop_avc(struct og_avc *config)
{
    if (config->pitch != 2080 || config->rows != 1392 || config->profile != 100 ||
        config->cropping || config->left || config->right || config->top || config->bottom)
        return 0;
    config->level = 50;
    config->right = (2080 - 2058) / 2;
    config->bottom = (1392 - 1372) / 2;
    config->cropping = 1;
    return 1;
}
