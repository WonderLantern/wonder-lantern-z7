// SPDX-License-Identifier: MIT
// Original Z7 C 3.80. See THIRD_PARTY_NOTICES.md for the reference implementations.
#include "pixel_shift.h"
#include "pixel_cal_lk.h"

static int supported(unsigned n) { return n==4 || n==8 || n==16 || n==32; }
static int within(int v,int max) { return v>=-max && v<=max; }
static PsPoint nominal(unsigned i,unsigned count)
{
    unsigned corner=i&3, phase=count>=16 ? (i>>2)&3 : 0;
    return (PsPoint){(corner==1 || corner==2)*4096+(phase==1 || phase==2)*2048,
                     -(corner>=2)*4096-(phase>=2)*2048};
}

int ps_plan(PsPlan *p,unsigned n)
{
    if (!p || !supported(n)) return 0;
    p->count=n;
    for (unsigned i=0;i<n;i++) {
        PsPoint d=nominal(i,n);
        p->command[i]=(PsPoint){d.x*20/4096,-d.y*18/4096};
    }
    return 1;
}

static int safe(PsPoint c)
{
    // Keep the complete approach inside the reference's tested envelope.
    return c.x>=0 && c.x<=30 && c.y>=0 && c.y<=27;
}

static int valid_plan(const PsPlan *p)
{
    if (!p || !supported(p->count) || p->command[0].x || p->command[0].y) return 0;
    for (unsigned i=0;i<p->count;i++) if (!safe(p->command[i])) return 0;
    return 1;
}

static int word(const uint8_t *t) { return (int16_t)(t[0]+256*t[1]); }

static int stable(const PsCamera *c,PsPoint target,int hold)
{
    uint8_t t[42];
    if (!c->read(c->ctx,t) || t[34]!=(hold ? 0x40 : 1)) return 0;
    for (int axis=0;axis<3;axis++) {
        int v=word(t+2*axis);
        if (hold && v!=-4*(axis ? target.y : target.x)) return 0;
        if (!within(v-word(t+36+2*axis),hold ? 24 : 48)) return 0;
    }
    return 1;
}

static int send_position(const PsCamera *c,PsPoint target)
{
    const uint8_t payload[10]={0,target.x,0,target.y,0,16,16,0,0,2};
    return c->position(c->ctx,payload);
}

static int move(const PsCamera *c,PsPoint target)
{
    if (!send_position(c,target)) return 0;
    unsigned run=0;
    for (int poll=0;poll<20;poll++) {
        if (!c->wait(c->ctx,100)) return 0;
        run=stable(c,target,1) ? run+1 : 0;
        if (run==2) return 1;
    }
    return 0;
}

enum PsStatus ps_capture(const PsPlan *p,const PsCamera *c,int closing)
{
    PsPoint center={0,0};
    if (!valid_plan(p) || !c || !c->snapshot || !c->read || !c->wait ||
        !c->position || !c->expose || !c->restore) return PS_INVALID;
    if (!c->wait(c->ctx,7000) || !stable(c,center,0) || !c->wait(c->ctx,100) ||
        !stable(c,center,0) || !c->snapshot(c->ctx)) return PS_NOT_READY;
    enum PsStatus result=PS_DONE;
    for (unsigned i=0;i<p->count+!!closing;i++) {
        PsPoint t=i==p->count ? center : p->command[i];
        PsPoint above={t.x,t.y+36};
        if (!move(c,above) || !move(c,t) || !c->wait(c->ctx,500) ||
            !stable(c,t,1) || !c->expose(c->ctx,i)) {
            result=PS_ABORTED;
            break;
        }
    }
    int centered=send_position(c,center);
    if (!c->restore(c->ctx) || !centered) return PS_RECOVERY_FAILED;
    return result;
}

// One bounded correction per measured axis. No partial update on a rejected round.
enum PsCalibration ps_calibrate(PsPlan *p,const PsFit *f,unsigned length,unsigned round)
{
    if (!valid_plan(p) || !f || length!=p->count+1 || !round || round>4) return PS_REJECT;
    unsigned n=p->count;
    if (f[0].d.x || f[0].d.y) return PS_REJECT;
    for (unsigned i=0;i<=n;i++)
        if (!f[i].valid || !within(f[i].d.x,3*PS_ONE) || !within(f[i].d.y,3*PS_ONE)) return PS_REJECT;
    PsPoint end=f[n].d,next[PS_MAX];
    if (!within(end.x,1024) || !within(end.y,1024)) return PS_REJECT;
    int changed=0;
    for (unsigned i=1;i<n;i++) {
        PsPoint d=nominal(i,n), c=p->command[i];
        int x=f[i].d.x-plk_sdiv(end.x*(int)i,n)-d.x;
        int y=f[i].d.y-plk_sdiv(end.y*(int)i,n)-d.y;
        if (!within(x,2048) || !within(y,2048)) return PS_REJECT;
        if (!within(x,512)) { c.x+=x>0 ? -1 : 1; changed=1; }
        if (!within(y,512)) { c.y+=y>0 ? 1 : -1; changed=1; }
        if (!safe(c)) return PS_REJECT;
        next[i]=c;
    }
    if (!changed && round>=2) return PS_VERIFIED;
    if (round==4) return PS_REJECT;
    for (unsigned i=1;i<n;i++) p->command[i]=next[i];
    return PS_RETRY;
}

struct Workspace {
    struct plk_tile base[PS_WINDOWS],current[PS_WINDOWS];
    struct plk_ref refs[PS_WINDOWS];
    uint32_t scratch[PLK_SCRATCH],green,ready;
};
_Static_assert((int)PS_TILE==(int)PLK_W,"registration tile size");
unsigned ps_workspace_bytes(void) { return sizeof(struct Workspace); }

PsFit ps_measure(void *workspace,const uint16_t *raw,int reference,PsPoint seed)
{
    static const uint8_t cfa[2][2]={{0,1},{3,2}};
    struct Workspace *w=workspace;
    PsFit bad={{0,0},0};
    if (!w || !raw || !within(seed.x,3*PS_ONE) || !within(seed.y,3*PS_ONE)) return bad;
    if (reference) w->ready=w->green=0;
    else if (!w->ready) return bad;
    struct plk_tile *tiles=reference ? w->base : w->current;
    for (unsigned k=0;k<PS_WINDOWS;k++)
        for (unsigned y=0;y<PS_TILE;y++)
            for (unsigned x=0;x<PS_TILE;x++) {
                if (*raw>16383) return bad;
                tiles[k].px[y][x]=*raw++;
            }
    uint32_t gains[4];
    if (!plk_gains(tiles,PS_WINDOWS,cfa,&w->green,gains)) return bad;
    int32_t x[PS_WINDOWS],y[PS_WINDOWS],mx[PS_WINDOWS],my[PS_WINDOWS];
    unsigned n=0;
    for (unsigned k=0;k<PS_WINDOWS;k++) {
        plk_prepare(&tiles[k],cfa,gains,w->scratch);
        if (reference) {
            w->refs[k].t=&tiles[k];
            plk_ref_init(&w->refs[k]);
            n+=!w->refs[k].status;
        } else {
            struct plk_result r=plk_track(&w->refs[k],&tiles[k],seed.x,seed.y,w->scratch);
            if (!r.status) { x[n]=mx[n]=r.dx; y[n]=my[n]=r.dy; n++; }
        }
    }
    if (n<4) return bad;
    if (reference) { w->ready=1; return (PsFit){{0,0},1}; }
    PsPoint d={plk_median(mx,n),plk_median(my,n)};
    unsigned agree=0;
    for (unsigned k=0;k<n;k++)
        agree+=within(x[k]-d.x,512) && within(y[k]-d.y,512);
    return (PsFit){d,3*agree>=2*n};
}

enum PsStatus ps_auto_calibrate(PsPlan *plan,const PsCamera *camera,PsReadWindows read_windows,
                                void *workspace,uint16_t *windows)
{
    if (!valid_plan(plan) || !camera || !read_windows || !workspace || !windows) return PS_INVALID;
    PsPlan trial;
    trial.count=plan->count;
    for (unsigned i=0;i<trial.count;i++) trial.command[i]=plan->command[i];
    for (unsigned round=1;round<=4;round++) {
        enum PsStatus status=ps_capture(&trial,camera,1);
        if (status!=PS_DONE) return status;
        PsFit fits[PS_MAX+1];
        for (unsigned i=0;i<=trial.count;i++) {
            if (!read_windows(camera->ctx,i,windows)) return PS_NO_FIT;
            PsPoint seed=nominal(i==trial.count ? 0 : i,trial.count);
            fits[i]=ps_measure(workspace,windows,!i,seed);
            if (!fits[i].valid) return PS_NO_FIT;
        }
        enum PsCalibration result=ps_calibrate(&trial,fits,trial.count+1,round);
        if (result==PS_REJECT) return PS_NO_FIT;
        if (result==PS_VERIFIED) {
            for (unsigned i=0;i<trial.count;i++) plan->command[i]=trial.command[i];
            return PS_DONE;
        }
    }
    return PS_NO_FIT;
}

// Drizzle onto an RGB band. Q5 output coordinates, Q10 bilinear weights.
// For 32 frames of 14-bit samples the weighted sum fits uint32_t.
int ps_accumulate(PsBand b,const uint16_t *raw,int left,int y,int length,PsPoint d)
{
    if (!b.pixels || !raw || (b.scale!=1 && b.scale!=2) || b.width<=0 || b.width>16512 ||
        b.top<0 || b.rows<=0 || b.rows>11008 || b.top>11008-b.rows ||
        left< -16 || length<=0 || length>8288 || left>8272-length || y< -8 || y>=5512 ||
        !within(d.x,3*PS_ONE) || !within(d.y,3*PS_ONE)) return 0;
    int sy=y*b.scale*32+((d.y*b.scale+64)>>7)-32*b.top;
    int sx=left*b.scale*32+((d.x*b.scale+64)>>7);
    for (int i=0;i<length;i++,sx+=32*b.scale) {
        if (raw[i]>16383) return 0;
        int channel=((left+i)&1)+(y&1);
        for (int j=0;j<2;j++) {
            int row=(sy>>5)+j;
            if ((unsigned)row>=(unsigned)b.rows) continue;
            int wy=j ? (sy&31) : 32-(sy&31);
            for (int k=0;k<2;k++) {
                int col=(sx>>5)+k;
                if ((unsigned)col>=(unsigned)b.width) continue;
                unsigned weight=wy*(k ? (sx&31) : 32-(sx&31));
                PsCell *cell=&b.pixels[row*b.width+col].rgb[channel];
                cell->sum+=weight*raw[i];
                cell->weight+=weight;
            }
        }
    }
    return 1;
}

int ps_resolve(const PsPixel *p,uint16_t rgb[3])
{
    if (!p || !rgb) return 0;
    for (int i=0;i<3;i++) if (!p->rgb[i].weight) return 0;
    for (int i=0;i<3;i++) {
        PsCell c=p->rgb[i];
        rgb[i]=plk_udiv(c.sum+c.weight/2,c.weight);
    }
    return 1;
}
