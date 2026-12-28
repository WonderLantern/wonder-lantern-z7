/* SPDX-License-Identifier: MIT
 * Sub-pixel registration of pixel-shift frames of a neutral (black-and-white)
 * target, for automatic calibration. Integer only: the module is built
 * soft-float and the Cortex-A9 has no hardware divider.
 *
 * On a neutral target each CFA channel is the same scene times a channel
 * gain, so scaling every channel to the green mean turns the raw into one
 * full-resolution grey image. That avoids the per-colour-plane aliasing that
 * biased the older green-proxy measurement by up to 0.8 px on sharp print.
 * Then: two [1 2 1] blur passes (sigma about 1 px), and Lucas-Kanade
 * translation of each tile against frame 0's tile. The frame is warped with
 * cubic B-spline interpolation (recursive prefilter, then 4-tap weights):
 * Keys bicubic left a bias of up to 0.017 px that followed the fraction of
 * the shift; the spline's is under 0.005 px.
 *
 * Simulated book-page print, 16-shot positions with +-0.15 px landing error,
 * floating-point reference of this method: worst error 0.0014-0.0057 px
 * (text 6-60 px), the same as the joint fit
 * (.private/research/20261204-auto-cal).
 *
 * Units: shifts in 1/4096 px (Q12). A frame's shift d means
 * frame(p) = reference(p + d). */
#ifndef Z7_PIXEL_CAL_LK_H
#define Z7_PIXEL_CAL_LK_H
#include <stdint.h>
#ifndef PLK_BLUR
#define PLK_BLUR 2u   /* [1 2 1] passes: sigma 0.71 px per pass in quadrature */
#endif

enum {
    PLK_T=96,                 /* tile interior, raw px */
    PLK_M=12,                 /* margin each side: shifts up to +-6 px, spline prefilter settles */
    PLK_W=PLK_T+2*PLK_M,      /* tile window read from the raw, even origin */
    PLK_ITERS=12, PLK_STOP=4, /* stop when a step is at most 1/1024 px */
    PLK_MAX_SHIFT=6*4096,
    PLK_SCRATCH=PLK_W*PLK_W+(PLK_T+2)*(PLK_T+2)+(PLK_T+5)*(PLK_T+2),   /* caller scratch, uint32 words (133 KB) */
    PLK_OK=0, PLK_FLAT=1, PLK_RANGE=2, PLK_MISMATCH=3, PLK_DIVERGED=4
};

/* Window of raw samples, black-subtracted, then scaled to grey and blurred in
 * place. cfa[y&1][x&1] gives the channel 0..3 of window pixel (x, y). */
struct plk_tile { uint16_t px[PLK_W][PLK_W]; };

/* Reference: the caller's prepared tile plus its Lucas-Kanade normal matrix. */
struct plk_ref {
    const struct plk_tile *t;
    int64_t a00,a01,a11;      /* sums of (2*grad)(2*grad)^T over the interior */
    int64_t var16;            /* sum of (ref-mean)^2, for the residual test */
    uint32_t status;
};

struct plk_result { int32_t dx,dy; uint32_t status,iters; uint32_t residual_q8; };

static uint32_t plk_udiv(uint64_t a,uint64_t b)
{
    if (!b) return 0;
    uint32_t q=0;
    for (int bit=31;bit>=0;--bit)
        if ((b<<bit)>>bit==b && (b<<bit)<=a) { a-=b<<bit;q|=1u<<bit; }
    return q;
}
static int32_t plk_sdiv(int64_t a,int64_t b)
{
    int neg=(a<0)!=(b<0);
    uint64_t ua=a<0 ? (uint64_t)-a : (uint64_t)a,ub=b<0 ? (uint64_t)-b : (uint64_t)b;
    if (ua>>62) return neg ? INT32_MIN : INT32_MAX;
    uint64_t q=plk_udiv(ua,ub);   /* callers keep |a/b| below 2^31 */
    return neg ? -(int32_t)q : (int32_t)q;
}

/* Channel gains (Q14) that scale each CFA channel to the reference's green
 * level, from the sums over n windows: one set per frame, so the frame's
 * colour balance and brightness (flicker, exposure drift) both match frame 0.
 * Per-window gains differ with the text inside each window and would leave a
 * fixed CFA pattern that pulls the measurement toward zero shift.
 * *green_q4 is the target green mean x16; 0 means "use this frame's own" and
 * returns it (frame 0). Returns 0 if a channel is empty or out of range.
 * cfa must name each channel 0..3 once (windows have even sizes), so every
 * channel has n * PLK_W^2 / 4 samples. Scalar sums: the module links no memset. */
static int plk_gains(const struct plk_tile *t,uint32_t n,const uint8_t cfa[2][2],uint32_t *green_q4,uint32_t gain[4])
{
    uint64_t s00=0,s01=0,s10=0,s11=0,sum[4];
    for (uint32_t i=0;i<n;++i)
        for (uint32_t y=0;y<PLK_W;y+=2u)
            for (uint32_t x=0;x<PLK_W;x+=2u) {
                s00+=t[i].px[y][x];s01+=t[i].px[y][x+1u];s10+=t[i].px[y+1u][x];s11+=t[i].px[y+1u][x+1u];
            }
    sum[cfa[0][0]]=s00;sum[cfa[0][1]]=s01;sum[cfa[1][0]]=s10;sum[cfa[1][1]]=s11;
    uint64_t cnt=(uint64_t)n*(PLK_W*PLK_W/4u);
    if (!sum[1] || !cnt) return 0;
    if (!*green_q4) *green_q4=plk_udiv(sum[1]<<4,cnt);
    for (uint32_t c=0;c<4u;++c) {
        if (!sum[c]) return 0;
        gain[c]=plk_udiv(((uint64_t)*green_q4*cnt)<<10,sum[c]);
        if (gain[c]>(8u<<14) || gain[c]<(1u<<12)) return 0;
    }
    return 1;
}

/* Scale each channel by its gain (Q14) to grey, then PLK_BLUR separable
 * [1 2 1]/4 passes. */
static void plk_prepare(struct plk_tile *t,const uint8_t cfa[2][2],const uint32_t gain[4],uint32_t *scratch)
{
    for (uint32_t y=0;y<PLK_W;++y)
        for (uint32_t x=0;x<PLK_W;++x) {
            uint32_t v=(t->px[y][x]*gain[cfa[y&1u][x&1u]]+(1u<<13))>>14;
            t->px[y][x]=(uint16_t)(v>65535u ? 65535u : v);
        }
    uint32_t (*h)[PLK_W]=(uint32_t (*)[PLK_W])scratch;
    for (uint32_t pass=0;pass<PLK_BLUR;++pass) {
    for (uint32_t y=0;y<PLK_W;++y)
        for (uint32_t x=0;x<PLK_W;++x) {
            uint32_t l=t->px[y][x ? x-1u : x],r=t->px[y][x+1u<PLK_W ? x+1u : x];
            h[y][x]=l+2u*t->px[y][x]+r;
        }
    for (uint32_t y=0;y<PLK_W;++y)
        for (uint32_t x=0;x<PLK_W;++x) {
            uint32_t u=h[y ? y-1u : y][x],d=h[y+1u<PLK_W ? y+1u : y][x];
            t->px[y][x]=(uint16_t)((u+2u*h[y][x]+d+8u)>>4);
        }
    }
}

/* Reference: normal matrix from central differences (2*grad, exact integers). */
static void plk_ref_init(struct plk_ref *r)
{
    int64_t a00=0,a01=0,a11=0,s=0,s2=0;
    for (uint32_t y=PLK_M;y<PLK_M+PLK_T;++y)
        for (uint32_t x=PLK_M;x<PLK_M+PLK_T;++x) {
            int32_t gx=(int32_t)r->t->px[y][x+1u]-(int32_t)r->t->px[y][x-1u];
            int32_t gy=(int32_t)r->t->px[y+1u][x]-(int32_t)r->t->px[y-1u][x];
            a00+=(int64_t)gx*gx;a01+=(int64_t)gx*gy;a11+=(int64_t)gy*gy;
            s+=r->t->px[y][x];s2+=(int64_t)r->t->px[y][x]*r->t->px[y][x];
        }
    r->a00=a00;r->a01=a01;r->a11=a11;
    /* var = s2 - s * mean, N = 96 * 96 */
    uint64_t mean_sq=(uint64_t)s*plk_udiv((uint64_t)s,(uint64_t)PLK_T*PLK_T);
    r->var16=(int64_t)((uint64_t)s2>mean_sq ? (uint64_t)s2-mean_sq : 0u);
    /* Both directions need texture: smaller/larger eigenvalue >= about 1/16. */
    int64_t tr=a00+a11;
    uint32_t sh=0;while ((tr>>sh)>=(1ll<<22)) ++sh;
    int64_t p=a00>>sh,q=a11>>sh,o=a01>>sh,t=tr>>sh;
    r->status=(p*q-o*o)*18>=t*t && tr>=(int64_t)PLK_T*PLK_T*4*16*16 ? PLK_OK : PLK_FLAT;
}

/* Cubic B-spline weights at fraction f (Q12), result Q12, sum 4096. */
static void plk_bspline(int32_t f,int32_t w[4])
{
    int32_t g=4096-f,f2=(f*f+2048)>>12,f3=(f2*f+2048)>>12,g3=(((g*g+2048)>>12)*g+2048)>>12;
    w[0]=(g3+3)/6;
    w[3]=(f3+3)/6;
    w[1]=(3*f3-6*f2+4*4096+3)/6;
    w[2]=4096-w[0]-w[1]-w[3];
}

/* Spline coefficients (x16) of a tile: the inverse of [1 4 1]/6 along rows,
 * then columns, as a causal and an anticausal first-order recursion with
 * pole z = sqrt(3) - 2 (Unser). Ends start from a constant extension; the
 * PLK_M margin lets that error decay (|z|^12 < 1e-6) before the interior. */
enum { PLK_Z=-17560 };   /* Q16 */
static void plk_coeff_line(int32_t *c,uint32_t n,uint32_t stride)
{
    int64_t p=((int64_t)c[0]*51687+32768)>>16;      /* c+[0] = s[0] / (1 - z), 1/(1-z) = 0.78868 */
    c[0]=(int32_t)p;
    for (uint32_t i=1;i<n;++i) { p=c[i*stride]+((PLK_Z*p+32768)>>16);c[i*stride]=(int32_t)p; }
    int64_t q=(p*13849+32768)>>16;                    /* c-[n-1] = -z c+[n-1] / (1 - z), = 0.21132 c+ */
    c[(n-1u)*stride]=(int32_t)(6*q);
    for (uint32_t i=n-1u;i--;) { q=(PLK_Z*(q-c[i*stride])+32768)>>16;c[i*stride]=(int32_t)(6*q); }
}
static void plk_coeffs(const struct plk_tile *t,int32_t *c)
{
    for (uint32_t y=0;y<PLK_W;++y) for (uint32_t x=0;x<PLK_W;++x) c[y*PLK_W+x]=16*(int32_t)t->px[y][x];
    for (uint32_t y=0;y<PLK_W;++y) plk_coeff_line(c+y*PLK_W,PLK_W,1);
    for (uint32_t x=0;x<PLK_W;++x) plk_coeff_line(c+x,PLK_W,PLK_W);
}

/* Spline value (x16) of coefficients c at p + s (s in Q12) for p over the
 * interior plus one pixel each side: out[(PLK_T+2)^2]; hp is (PLK_T+5) x
 * (PLK_T+2) scratch. */
enum { PLK_E=PLK_T+2 };
static void plk_warp(const int32_t *c,int32_t s_x,int32_t s_y,int32_t *out,int32_t *hp)
{
    int32_t ix=s_x>>12,iy=s_y>>12,wx[4],wy[4];
    plk_bspline(s_x&4095,wx);plk_bspline(s_y&4095,wy);
    for (uint32_t j=0;j<PLK_E+3u;++j) {
        const int32_t *src=c+((int32_t)(PLK_M-2u+j)+iy)*PLK_W+(int32_t)(PLK_M-2)+ix;
        int32_t *h=hp+j*PLK_E;
        for (uint32_t x=0;x<PLK_E;++x)
            h[x]=(int32_t)(((int64_t)wx[0]*src[x]+(int64_t)wx[1]*src[x+1u]+(int64_t)wx[2]*src[x+2u]+(int64_t)wx[3]*src[x+3u]+2048)>>12);
    }
    for (uint32_t y=0;y<PLK_E;++y) {
        const int32_t *h=hp+y*PLK_E;
        for (uint32_t x=0;x<PLK_E;++x)
            out[y*PLK_E+x]=(int32_t)(((int64_t)wy[0]*h[x]+(int64_t)wy[1]*h[x+PLK_E]+(int64_t)wy[2]*h[x+2u*PLK_E]+(int64_t)wy[3]*h[x+3u*PLK_E]+2048)>>12);
    }
}

/* Frame tile vs reference: d (Q12) such that frame(p) = ref(p + d). init is the
 * expected shift (from the series' commands). Forward-additive Lucas-Kanade:
 * the frame is warped back by d, gradients come from the reference. */
static struct plk_result plk_track(const struct plk_ref *r,const struct plk_tile *f,int32_t init_dx,int32_t init_dy,
                                   uint32_t *scratch)
{
    struct plk_result out={init_dx,init_dy,r->status,0,0};
    if (r->status) return out;
    uint32_t sh=0;int64_t big=r->a00>r->a11 ? r->a00 : r->a11;
    while ((big>>sh)>=(1ll<<21)) ++sh;
    int64_t a00=r->a00>>sh,a01=r->a01>>sh,a11=r->a11>>sh,det=a00*a11-a01*a01;
    if (det<=0) { out.status=PLK_FLAT;return out; }
    int32_t *cf=(int32_t *)scratch,*wf=cf+PLK_W*PLK_W,*hp=wf+PLK_E*PLK_E;
    plk_coeffs(f,cf);
    int64_t e2=0;
    for (uint32_t it=0;it<PLK_ITERS;++it) {
        if (out.dx>PLK_MAX_SHIFT || out.dx<-PLK_MAX_SHIFT || out.dy>PLK_MAX_SHIFT || out.dy<-PLK_MAX_SHIFT) {
            out.status=PLK_RANGE;return out;
        }
        plk_warp(cf,-out.dx,-out.dy,wf,hp);           /* frame(p - d), x16 */
        int64_t b0=0,b1=0;e2=0;
        for (uint32_t y=0;y<PLK_T;++y) {
            const uint16_t *ref=r->t->px[PLK_M+y]+PLK_M;
            const uint16_t *up=r->t->px[PLK_M+y-1u]+PLK_M,*dn=r->t->px[PLK_M+y+1u]+PLK_M;
            const int32_t *F=wf+(y+1u)*PLK_E+1;
            for (uint32_t x=0;x<PLK_T;++x) {
                int32_t e=F[x]-16*(int32_t)ref[x];                                   /* 16 * error */
                int32_t gx=(int32_t)ref[x+1u]-(int32_t)ref[(int32_t)x-1],gy=(int32_t)dn[x]-(int32_t)up[x];   /* 2 * grad */
                b0+=(int64_t)gx*e;b1+=(int64_t)gy*e;e2+=((int64_t)e*e)>>8;
            }
        }
        /* delta = (sum g g^T / 4)^-1 (sum g e / 2) / 16, in Q12: 512 * A^-1 b */
        b0>>=sh;b1>>=sh;
        if (b0>(1ll<<31) || b0<-(1ll<<31) || b1>(1ll<<31) || b1<-(1ll<<31)) { out.status=PLK_DIVERGED;return out; }
        int32_t ddx=plk_sdiv((a11*b0-a01*b1)*512,det),ddy=plk_sdiv((a00*b1-a01*b0)*512,det);
        out.dx+=ddx;out.dy+=ddy;out.iters=it+1u;
        if (ddx<=PLK_STOP && ddx>=-PLK_STOP && ddy<=PLK_STOP && ddy>=-PLK_STOP) break;
    }
    /* Residual relative to the reference's contrast. */
    out.residual_q8=r->var16 ? plk_udiv((uint64_t)e2<<8,(uint64_t)r->var16) : 0xffffffffu;
    if (out.residual_q8>16u) out.status=PLK_MISMATCH;   /* match must explain >= 15/16 of the contrast */
    return out;
}

/* Median of n values (n <= 32), sorted in place. */
static int32_t plk_median(int32_t *v,uint32_t n)
{
    for (uint32_t i=1;i<n;++i) for (uint32_t j=i;j && v[j-1u]>v[j];--j) { int32_t t=v[j];v[j]=v[j-1u];v[j-1u]=t; }
    return n ? (n&1u ? v[n/2u] : (v[n/2u-1u]+v[n/2u])/2) : 0;
}
#endif
