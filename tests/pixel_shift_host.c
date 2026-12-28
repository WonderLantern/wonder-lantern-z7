#include "pixel_shift.h"
#include <assert.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    int moves,frames,restore,bad,timeout,cancel,fail,reads;
    uint8_t x,y;
} Fake;

static int snapshot(void *v) { return ((Fake *)v)->bad!=1; }
static int position(void *v,const uint8_t *p)
{
    Fake *f=v;
    assert(!p[0] && !p[2] && !p[4] && p[5]==16 && p[6]==16 && !p[7] && !p[8] && p[9]==2);
    f->moves++; f->x=p[1]; f->y=p[3]; f->reads=0;
    assert(f->x<=30 && f->y<=63);
    return f->moves!=f->fail;
}
static int telemetry(void *v,uint8_t *p)
{
    Fake *f=v;
    memset(p,0,42);
    p[34]=f->moves ? 0x40 : 1;
    for (int a=0;a<3;a++) {
        uint16_t t=-4*(a ? f->y : f->x);
        p[2*a]=p[36+2*a]=t;
        p[2*a+1]=p[37+2*a]=t>>8;
    }
    if (f->moves && (f->timeout || !f->reads++)) p[36]^=128;
    return 1;
}
static int delay(void *v,unsigned ms) { return !(((Fake *)v)->cancel && ms==500); }
static int shoot(void *v,unsigned i)
{
    Fake *f=v;
    assert(f->reads==4 && i==(unsigned)f->frames && f->moves==2*(int)(i+1));
    f->frames++;
    return 1;
}
static int restore(void *v)
{
    Fake *f=v;
    assert(!f->x && !f->y);
    f->restore++;
    return 1;
}

static void capture(void)
{
    PsPlan p;
    Fake f={0};
    PsCamera c={&f,snapshot,position,telemetry,delay,shoot,restore};
    assert(!ps_plan(&p,24));
    assert(ps_plan(&p,16));
    assert(p.command[10].x==30 && p.command[10].y==27);
    assert(ps_capture(&p,&c,1)==PS_DONE && f.frames==17 && f.moves==35 && f.restore==1);
    f=(Fake){.bad=1};
    assert(ps_capture(&p,&c,0)==PS_NOT_READY && !f.moves);
    f=(Fake){.cancel=1};
    assert(ps_capture(&p,&c,0)==PS_ABORTED && !f.frames && f.restore);
    f=(Fake){.timeout=1};
    assert(ps_capture(&p,&c,0)==PS_ABORTED && !f.frames && f.restore);
    f=(Fake){.fail=3};
    assert(ps_capture(&p,&c,0)==PS_ABORTED && f.frames==1 && f.restore);
    f=(Fake){.fail=33};
    assert(ps_capture(&p,&c,0)==PS_RECOVERY_FAILED && f.restore);
    p.command[10].y++;
    assert(ps_capture(&p,&c,0)==PS_INVALID);
}

static void calibrate(void)
{
    PsPlan p;
    ps_plan(&p,4);
    PsFit f[]={{{0,0},1},{{4096+700+200,0},1},{{4096+400,-4096+650},1},
               {{600,-4096},1},{{800,0},1}};
    f[3].valid=0;
    assert(ps_calibrate(&p,f,5,1)==PS_REJECT && p.command[1].x==20);
    f[3].valid=1;
    assert(ps_calibrate(&p,f,5,1)==PS_RETRY && p.command[1].x==19 && p.command[2].y==19);
    assert(ps_calibrate(&p,f,5,4)==PS_REJECT && p.command[1].x==19);
    f[1].d.x-=205; f[2].d.y-=228;
    assert(ps_calibrate(&p,f,5,2)==PS_VERIFIED);
    f[4].d.x=1025;
    assert(ps_calibrate(&p,f,5,2)==PS_REJECT);
}

static void measure(void)
{
    void *w=calloc(1,ps_workspace_bytes());
    assert(w);
    static uint16_t raw[PS_WINDOWS*PS_TILE*PS_TILE];
    PsPoint zero={0,0};
    assert(!ps_measure(w,raw,1,zero).valid);
    for (int frame=0;frame<2;frame++) {
        for (int i=0;i<PS_WINDOWS*PS_TILE*PS_TILE;i++) {
            double x=i%PS_TILE+frame*1.375,y=i/PS_TILE-frame*0.625;
            raw[i]=4000+800*sin(x*.33+y*.11)+600*cos(y*.41-x*.13)+350*sin(y*.22+x*.49);
        }
        PsFit f=ps_measure(w,raw,!frame,(PsPoint){frame*6144,-frame*2048});
        assert(f.valid && abs(f.d.x-frame*5632)<100 && abs(f.d.y+frame*2560)<100);
    }
    free(w);
}

static int windows(void *v,unsigned frame,uint16_t *raw)
{
    Fake *f=v;
    assert(f->frames==5 && f->restore);
    if (frame==4) { f->moves=f->frames=0; }
    if (f->bad==2 && f->restore==2) return 0;
    double dx=(frame==1 || frame==2) ? (f->restore==1 ? 1.16 : 1.11) : 0;
    double dy=frame==2 || frame==3 ? -1 : 0;
    for (int i=0;i<PS_WINDOWS*PS_TILE*PS_TILE;i++) {
        double x=i%PS_TILE+dx,y=i/PS_TILE+dy;
        raw[i]=4000+800*sin(x*.33+y*.11)+600*cos(y*.41-x*.13)+350*sin(y*.22+x*.49);
    }
    return 1;
}

static void automatic(void)
{
    static uint16_t raw[PS_WINDOWS*PS_TILE*PS_TILE];
    void *w=calloc(1,ps_workspace_bytes());
    Fake f={.bad=2};
    PsCamera c={&f,snapshot,position,telemetry,delay,shoot,restore};
    PsPlan p;
    ps_plan(&p,4);
    assert(ps_auto_calibrate(&p,&c,windows,w,raw)==PS_NO_FIT);
    assert(f.restore==2 && p.command[1].x==20);
    f=(Fake){0};
    assert(ps_auto_calibrate(&p,&c,windows,w,raw)==PS_DONE);
    assert(f.restore==2 && p.command[1].x==19 && p.command[2].x==19);
    free(w);
}

static void drizzle(unsigned n)
{
    PsPlan p;
    assert(ps_plan(&p,n));
    int s=n>=16 ? 2 : 1;
    PsPixel pixels[32]={0};
    PsBand b={pixels,8,2,4,s};
    uint16_t rgb[3];
    assert(!ps_resolve(pixels,rgb));
    for (unsigned k=0;k<n;k++) {
        PsPoint d={p.command[k].x*4096/20,-p.command[k].y*4096/18};
        for (int y=-2;y<9;y++) {
            uint16_t row[12];
            for (int x=-2;x<10;x++) {
                int color=(x&1)+(y&1);
                row[x+2]=1000*(color+1)+x*s+d.x*s/4096+20*(y*s+d.y*s/4096);
            }
            assert(ps_accumulate(b,row,-2,y,12,d));
        }
    }
    for (int i=0;i<32;i++) {
        assert(ps_resolve(pixels+i,rgb));
        for (int c=0;c<3;c++) assert(rgb[c]==1000*(c+1)+i%8+20*(2+i/8));
    }
    PsPixel q[4]={0};
    uint16_t value=100;
    assert(ps_accumulate((PsBand){q,2,0,2,2},&value,0,0,1,(PsPoint){512,1024}));
    assert(q[0].rgb[0].weight==384 && q[3].rgb[0].weight==128);
}
int main(void)
{
    capture(); calibrate(); measure(); automatic();
    for (unsigned n=4;n<=32;n*=2) drizzle(n);
}
