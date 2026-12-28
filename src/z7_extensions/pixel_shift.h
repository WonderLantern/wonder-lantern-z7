// SPDX-License-Identifier: MIT
#ifndef WL_Z7_PIXEL_SHIFT_H
#define WL_Z7_PIXEL_SHIFT_H
#include <stdint.h>

enum { PS_MAX=32, PS_ONE=4096, PS_WINDOWS=6, PS_TILE=120 };
typedef struct { int x,y; } PsPoint;
// d in Q12 RAW pixels: frame(p) = reference(p + d). Positive D7 Y gives negative d.y.
typedef struct { PsPoint d; unsigned valid; } PsFit;
typedef struct { unsigned count; PsPoint command[PS_MAX]; } PsPlan;
typedef struct {
    void *ctx;
    // All operations are synchronous. On failure drain outstanding requests before return.
    int (*snapshot)(void *); // Save valid D2 parameters before any move
    int (*position)(void *,const uint8_t payload[10]); // F1F1
    int (*read)(void *,uint8_t telemetry[42]); // F040, window 0x0FE0
    int (*wait)(void *,unsigned ms); // false on cancellation
    int (*expose)(void *,unsigned frame); // wait for a new still and release completion
    int (*restore)(void *); // restore D2, verify normal VR and restore capture settings
} PsCamera;
enum PsStatus { PS_DONE, PS_INVALID, PS_NOT_READY, PS_ABORTED, PS_RECOVERY_FAILED, PS_NO_FIT };
int ps_plan(PsPlan *,unsigned count);
enum PsStatus ps_capture(const PsPlan *,const PsCamera *,int closing_center);

enum PsCalibration { PS_REJECT, PS_RETRY, PS_VERIFIED };
// Supply count+1 fits, including the closing centre. Only publish a VERIFIED plan.
enum PsCalibration ps_calibrate(PsPlan *,const PsFit *,unsigned length,unsigned round);
// Read six windows for a captured frame, in identical positions each time.
typedef int (*PsReadWindows)(void *ctx,unsigned frame,uint16_t *out);
enum PsStatus ps_auto_calibrate(PsPlan *,const PsCamera *,PsReadWindows,void *workspace,uint16_t *windows);
unsigned ps_workspace_bytes(void);
// Caller supplies 8-byte aligned workspace and six consecutive 120x120, even-origin,
// black-subtracted RGGB windows. Zero the workspace once. Start each series with reference=1.
PsFit ps_measure(void *workspace,const uint16_t *windows,int reference,PsPoint seed);

typedef struct { uint32_t sum,weight; } PsCell;
typedef struct { PsCell rgb[3]; } PsPixel;
// Zero the band before the first frame. Feed each source row once per frame,
// including a halo around the band. Coordinates relative to the active crop.
typedef struct { PsPixel *pixels; int width,top,rows,scale; } PsBand;
int ps_accumulate(PsBand,const uint16_t *raw,int left,int y,int length,PsPoint d);
int ps_resolve(const PsPixel *,uint16_t rgb[3]);
#endif
