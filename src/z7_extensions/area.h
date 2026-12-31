/* C 3.80 still area shortcuts. Indices live only in the UI. */
static const uint8_t area_raw[] = {0, 1, 2, 8, 4, 0, 1, 4};
static const uint8_t area_profile[] = {0, 0, 0, 0, 0, 2, 3, 1};

static unsigned crop_index(unsigned raw)
{
    for (unsigned i = 8; i--;)
        if (area_raw[i] == raw && (i < 5 || area_profile[i] == XPAN_AREA))
            return i;
    return 0;
}

unsigned crop_current(void)
{
    return crop_index(XPAN_WORD(0xa24e3044));
}

static void crop_select(unsigned index)
{
    if (XPAN_AREA != area_profile[index]) {
        XPAN_AREA = area_profile[index];
        XPAN_PENDING = 1;
    }
}

void crop_apply(unsigned index)
{
    if (!MORE_AREAS || index >= 8 || REMOVED || XPAN_WORD(0xa24e1e00)) return;
    crop_select(index);
    FW(void (*)(unsigned, unsigned), 0x104065b0)(0x402, area_raw[index]);
}

void crop_tile(volatile unsigned *atlas, const uint16_t *icons)
{
    unsigned i = !MORE_AREAS || REMOVED || XPAN_WORD(0xa24e1e00) ? 0 : crop_current();
    for (unsigned j = 0; j < 5; ++j)
        atlas[5*j+2] = icons[i >= 5 && area_raw[j] == area_raw[i] ? i : j];
}

unsigned crop_dial(unsigned scene, unsigned event, unsigned a, unsigned b, unsigned *movement)
{
    (void)scene; (void)a; (void)b;
    unsigned old = crop_current();
    unsigned next = (old + (event == 0x40 || event == 0x43 ? 7 : 1)) & 7;
    crop_apply(next);
    FW(void (*)(unsigned, unsigned, unsigned, unsigned *, unsigned), 0x103df72c)
        (event, old, next, movement, 8);
    return 1;
}

typedef struct { unsigned value, label, icon, enabled; } AreaRow;

unsigned crop_fn(const AreaRow *rows, unsigned count, unsigned current, int steps)
{
    for (unsigned i = 0; i < 5; ++i)
        if (!rows[i].enabled || rows[i].value != area_raw[i])
            return FW(unsigned (*)(const AreaRow *, unsigned, unsigned, int, unsigned), 0x10129e16)
                (rows, count, current, steps, 1);
    if (current >= 5) return current;
    unsigned next = (crop_index(rows[current].value) + (unsigned)steps) & 7;
    crop_select(next);
    return next < 5 ? next : next == 5 ? 0 : next == 6 ? 1 : 4;
}

#ifndef Z7_XPAN_OBSERVE
/* Bounds are relative to the native plane. M/S use Nikon's intermediate
 * coordinates, not the dimensions of the final JPEG. Keep the optical center. */
unsigned crop_descriptor(const uint8_t *ctx, uint16_t *desc, const uint16_t *sizes)
{
    unsigned profile = XPAN_AREA, index = ctx[0x22];
    if (!MORE_AREAS || !profile || profile > 3 || index > 2 || REMOVED || XPAN_WORD(0xa24e1e00) ||
        ctx[0x26] || ctx[0] != CROP_BACKEND || ctx[0] != XPAN_WORD(0xa24e3044) ||
        desc[0] != 8288 || desc[1] != 5520) return 0;
    unsigned w = profile == 3 ? 5408 : 8256;
    unsigned h = profile == 1 ? 4640 : profile == 3 ? 3600 : 5504;
    if (desc[2] != w+32 || desc[3] != h+16 || desc[4] != (8256-w)/2 ||
        desc[5] != (5504-h)/2) return 0;
    sizes += 6*(profile-1);
    unsigned width = desc[10]-desc[8], height = desc[11]-desc[9];
    if (width > w || height > h || width < w/2 || height < h/2) return 0;
    unsigned x = (width*sizes[0]+w)/(2*w), y = (height*sizes[1]+h)/(2*h);
    desc[8] = desc[6]-x;
    desc[9] = desc[7]-y;
    desc[10] = desc[6]+x;
    desc[11] = desc[7]+y;
    desc[12] = index ? sizes[2*index] : 0;
    desc[13] = index ? sizes[2*index+1] : 0;
    return 1;
}
#endif
