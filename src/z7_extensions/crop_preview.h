/* C 3.80 processed photo plane. Keep the native pitch, HUD and DMA inputs. */
#include "preview_memory.h"
#define VIEW_SLOT (1280u * 960u * 3u / 2u)

static unsigned preview_active(unsigned output, unsigned profile)
{
    unsigned pages = XPAN_WORD(0xa181f91c);
    return MORE_AREAS && !REMOVED && profile == XPAN_AREA && !XPAN_WORD(0xa24e1e00) &&
        XPAN_WORD(0xa24e3044) == CROP_BACKEND && XPAN_BYTE(0xa1815cdc) == 9 &&
        !XPAN_BYTE(0xa201d510) && XPAN_BYTE(0xa201d65a) != 4 &&
        XPAN_WORD(0xa181c764) == output && (XPAN_WORD(0xa1821394)&7) == output &&
        pages >= 0xa1800000 && pages <= 0xac3ffff0 && !(pages&3) && !XPAN_WORD(pages+8);
}

/* Sample the central rectangle at the destination pixel centers. UV is
 * interleaved 4:2:0, so move chroma in pairs and keep all edges even. */
static void preview_scale(uint8_t *dst, const uint8_t *src, unsigned w, unsigned h,
                          unsigned sw, unsigned sh, unsigned dw, unsigned dh, unsigned uv)
{
    unsigned dx = (w-dw)/2 & ~1u, dy = (h-dh)/2 & ~1u;
    unsigned sx = (w-sw)/2 & ~1u, sy = (h-sh)/2 & ~1u;
    unsigned step = (sw<<16)/dw, stride = 1u<<uv;
    unsigned pad = uv ? 128 : 16;
    for (unsigned y=0; y<(h>>uv); y++, dst+=w) {
        unsigned row = y-(dy>>uv);
        if (row >= (dh>>uv)) {
            for (unsigned x=0; x<w; ++x) dst[x] = pad;
            continue;
        }
        const uint8_t *line = src + ((sy>>uv) + (2*row+1)*sh/(2*dh))*w + sx;
        for (unsigned x=0; x<dx; ++x) dst[x] = pad;
        for (unsigned x=dx+dw; x<w; ++x) dst[x] = pad;
        if (dw == sw) {
            for (unsigned x=0; x<dw; x+=2) *(uint16_t *)(dst+dx+x) = *(const uint16_t *)(line+x);
        } else if (uv) {
            for (unsigned x=0, pos=step/2; x<dw; x+=stride, pos+=step)
                *(uint16_t *)(dst+dx+x) = ((const uint16_t *)line)[pos>>16];
        } else {
            for (unsigned x=0, pos=step/2; x<dw; ++x, pos+=step)
                dst[dx+x] = line[pos>>16];
        }
    }
}

uint64_t crop_preview(const uint8_t *frame, const uint32_t *driver)
{
    unsigned p = XPAN_AREA;
    if (!p || p > 3 || frame[0] != 4 || capture_busy()) return 0;
    unsigned output = XPAN_WORD(0xa181c764), ctrl = driver[4], geom = driver[8];
    if ((output != 1 && output != 4) || XPAN_BYTE(driver) != (output == 4) || !preview_active(output, p) ||
        (ctrl != 0xa1801234 && ctrl != 0xa1801250) || geom < 0xa1800000 ||
        geom > 0xac3ff000 || (geom & 3)) return 0;
    unsigned controller = XPAN_WORD(ctrl+4);
    if ((controller && controller != 0x4000) || (output == 1 && controller != 0x4000)) return 0;
    const uint16_t *g = (const uint16_t *)(geom+0x23c);
    unsigned w = g[0], h = g[5], n = w*h;
    if (g[2] || g[3] || g[4] != w || g[6] || g[7] ||
        !((w == 1024 && h == 682) || (output == 4 && w == 1280 && h == 960))) return 0;
    unsigned y = XPAN_WORD(frame+0xe8), uv = XPAN_WORD(frame+0xec);
    unsigned dst = XPAN_WORD(Z7_ACTIVE_IMAGE) + Z7_FRAME_OFFSET;
    if (LCD_REG(0x210) == dst) dst += VIEW_SLOT;
    if (!hold_memory(y,n,0) || !hold_memory(uv,n/2,0) || uv < y+n ||
        !hold_memory(dst,VIEW_SLOT,1)) return 0;
    unsigned sw = w, sh = (w*2/3+1)&~1u, dw = w, dh = sh;
    if (p == 3) {
        sw = (w*4128/5408+1)&~1u;
        sh = (sh*2752/3600+1)&~1u;
    } else if (p == 2) {
        sw = (w*7328/8256+1)&~1u;
        dw = h == 960 ? w : sw;
        dh = h;
    } else {
        sh = dh = (w*24/65+1)&~1u;
    }
    for (unsigned i=0; i<n; i+=64) {
        __asm__ volatile("mcr p15,0,%0,c7,c6,1" :: "r"(y+i) : "memory");
        if (i < n/2) __asm__ volatile("mcr p15,0,%0,c7,c6,1" :: "r"(uv+i) : "memory");
    }
    __asm__ volatile("dsb sy" ::: "memory");
    preview_scale((uint8_t *)dst,(const uint8_t *)y,w,h,sw,sh,dw,dh,0);
    preview_scale((uint8_t *)(dst+n),(const uint8_t *)uv,w,h,sw,sh,dw,dh,1);
    hold_publish(dst,n+n/2);
    if (capture_busy() || !preview_active(output,p) || driver[4] != ctrl || driver[8] != geom)
        return 0;
    return ((uint64_t)(dst+n-uv)<<32) | (dst-y);
}
