/* Metadata-only diagnostic for the original Z7 C 3.80 still JPEG path. */
#include <stdint.h>

#define CAPACITY 64u
#define LOG_MAGIC 0x474c375au /* Z7LG */
#define VERSION 2u
#define FOOTER 0x444e4537u /* 7END */
#define SUCCESS 0x04390080
#define FW(type, address) ((type)(uintptr_t)((address) | 1))

typedef struct {
    uint32_t kind, site, context, job, input, output, y, chroma;
    uint32_t destination, length, geometry, strides, flags, related, extra0, extra1;
} Record;

typedef struct {
    uint32_t magic, version, record_bytes, capacity, count, dropped, crc, reserved;
} Header;

_Static_assert(sizeof(Record) == 64, "JPEG trace wire record");
_Static_assert(sizeof(Header) == 32, "JPEG trace wire header");

static uint32_t append_busy, export_busy, count, dropped, exported, exported_drops;
static Record records[CAPACITY];

static int claim(uint32_t *lock)
{
    uint32_t expected = 0;
    return __atomic_compare_exchange_n(lock, &expected, 1u, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED);
}

static void release(uint32_t *lock)
{
    __atomic_store_n(lock, 0u, __ATOMIC_RELEASE);
}

static void note_drop(void)
{
    __atomic_fetch_add(&dropped, 1u, __ATOMIC_RELAXED);
}

static uint32_t word(uint32_t base, unsigned offset)
{
    return *(const volatile uint32_t *)(uintptr_t)(base + offset);
}

static uint32_t half(uint32_t base, unsigned offset)
{
    return *(const volatile uint16_t *)(uintptr_t)(base + offset);
}

/* The descriptors and codec work objects are CPU RAM. Never follow image planes. */
static int descriptor(uint32_t address, unsigned size)
{
    return !(address & 3u) && address >= 0xa1800000u && address <= 0xac400000u - size;
}

static void append(const Record *entry)
{
    if (!claim(&append_busy)) {
        note_drop();
        return;
    }
    uint32_t n = __atomic_load_n(&count, __ATOMIC_RELAXED);
    if (n >= CAPACITY) {
        note_drop();
    } else {
        records[n] = *entry;
        /* Entries in the published prefix remain immutable during export. */
        __atomic_store_n(&count, n + 1, __ATOMIC_RELEASE);
    }
    release(&append_busy);
}

void trace_submit(uint32_t job, uint32_t context, uint32_t lr)
{
    uint32_t site = (lr & ~1u) - 4u;
    switch (site) {
    case 0x100b0b12: case 0x100b0c64: case 0x100b0ea6: case 0x100b1016: case 0x100b11b0:
        break;
    default:
        return;
    }
    Record entry = {.kind = 1, .site = site, .context = context, .job = job};
    if (descriptor(job, 0x30)) {
        entry.input = word(job, 0);
        entry.output = word(job, 4);
        entry.flags = word(job, 0xc);
        entry.extra0 = word(job, 0x28);
        entry.extra1 = word(job, 0x2c);
        if (descriptor(entry.input, 0x1c)) {
            entry.y = word(entry.input, 0x14);
            entry.chroma = word(entry.input, 0x18);
            entry.geometry = half(entry.input, 0xa) | (half(entry.input, 0xc) << 16);
            entry.strides = half(entry.input, 2) | (half(entry.input, 4) << 16);
            entry.related = word(entry.input, 0) & 255u;
        }
        if (descriptor(entry.output, 0x10)) {
            entry.destination = word(entry.output, 8);
            entry.length = word(entry.output, 0xc);
        }
    }
    append(&entry);
}

void trace_complete(uint32_t prepared)
{
    if (!descriptor(prepared, 0xe0))
        return;
    uint32_t output = word(prepared, 0xd8), destination = word(prepared, 0x1c);
    uint32_t y = word(prepared, 0x14), chroma = word(prepared, 0x18);
    uint32_t n = __atomic_load_n(&count, __ATOMIC_ACQUIRE);
    while (n) {
        const Record *submit = &records[--n];
        if (submit->kind != 1)
            continue;
        int output_match = output && submit->output == output && submit->destination == destination;
        int planes_match = !output && y && chroma && submit->y == y && submit->chroma == chroma;
        if (output_match || planes_match) {
            Record entry = {.kind = 2, .site = 0x100a2f96, .context = submit->context,
                            .job = prepared, .input = output_match ? 1u : 2u, .output = output,
                            .y = y, .chroma = chroma, .destination = destination,
                            .geometry = half(prepared, 2) | (half(prepared, 4) << 16),
                            .length = word(prepared, 0x48), .flags = word(prepared, 0x40) & 255u,
                            .related = n + 1, .extra0 = word(prepared, 0xd4),
                            .extra1 = word(prepared, 0xdc)};
            append(&entry);
            return;
        }
    }
}

void trace_saved(uint32_t record, uint32_t arg2, uint32_t arg3)
{
    if (__atomic_load_n(&count, __ATOMIC_ACQUIRE)) {
        Record entry = {.kind = 3, .site = 0x1026fb52, .job = record, .extra0 = arg2, .extra1 = arg3};
        append(&entry);
    }
}

static void trace_write(uint32_t site, uint32_t status, uint32_t address,
                        uint32_t requested, const volatile uint32_t *stack)
{
    uint32_t dcf = stack[2];
    if ((dcf & 15u) != 0u && (dcf & 15u) != 3u)
        return;
    /* The error path can leave the caller's actual-count word untouched. */
    unsigned object_writer = site == 0x1026fd2a;
    unsigned success = status == (object_writer ? SUCCESS : 0u);
    Record entry = {.kind = 4, .site = site, .job = dcf, .output = stack[1],
                    .destination = address, .length = success ? stack[0] : 0u,
                    .flags = status, .extra0 = requested};
    if (object_writer && success && descriptor(entry.output, 0x18) && half(entry.output, 4) != 2u) {
        entry.geometry = word(entry.output, 0x10);
        entry.strides = word(entry.output, 0x14);
        entry.related = 1u;
    }
    append(&entry);
}

void trace_object_write(uint32_t status, uint32_t address, uint32_t requested,
                        const volatile uint32_t *stack)
{
    trace_write(0x1026fd2a, status, address, requested, stack);
}

void trace_direct_write(uint32_t status, uint32_t address, uint32_t requested,
                        const volatile uint32_t *stack)
{
    trace_write(0x1026fdd4, status, address, requested, stack);
}

typedef struct {
    const char *path;
    uint32_t mode;
    int handle;
    uint32_t rest[9];
} File;

typedef int (*Open)(File *, unsigned, unsigned);
typedef int (*Close)(File *);
typedef int (*RawClose)(int);
typedef int (*Read)(File *, void *, unsigned, unsigned *);
typedef int (*Seek)(File *, unsigned, unsigned, unsigned *);
typedef int (*Write)(int, const void *, unsigned, unsigned *);

static uint32_t crc32(const unsigned char *bytes, unsigned size)
{
    uint32_t value = ~0u;
    for (unsigned i = 0; i < size; ++i) {
        value ^= bytes[i];
        for (unsigned bit = 0; bit < 8; ++bit)
            value = (value >> 1) ^ ((value & 1u) ? 0xedb88320u : 0);
    }
    return ~value;
}

static int seek(File *file, unsigned offset)
{
    unsigned position = ~0u;
    return FW(Seek, 0x102d86e6)(file, offset, 0, &position) == 1 && position == offset;
}

static int read(File *file, void *data, unsigned request, unsigned expected)
{
    unsigned size = 0;
    return FW(Read, 0x102d86d8)(file, data, request, &size) == SUCCESS && size == expected;
}

static int write(File *file, const void *data, unsigned expected)
{
    unsigned size = 0;
    return FW(Write, 0x1027c048)(file->handle, data, expected, &size) == 0 && size == expected;
}

static int close(File *file)
{
    if (FW(Close, 0x102d85f2)(file) == SUCCESS)
        return 1;
    if (file->handle >= 0)
        FW(RawClose, 0x1027bfcc)(file->handle);
    return 0;
}

static int export(const Header *snapshot)
{
    File file = {.path = "A:\\Z7JPG.LOG", .handle = -1};
    if (FW(Open, 0x102d8566)(&file, 2, 0) != SUCCESS) {
        if (file.handle >= 0)
            close(&file);
        return 0;
    }
    Header old;
    uint32_t footer[3];
    int ok = read(&file, &old, sizeof(old), sizeof(old)) &&
        old.magic == LOG_MAGIC && old.version == VERSION && old.record_bytes == sizeof(Record) &&
        old.capacity == CAPACITY &&
        seek(&file, sizeof(Header) + sizeof(records)) &&
        read(&file, footer, 9, 8) && footer[0] == FOOTER && footer[1] == ~FOOTER &&
        seek(&file, sizeof(Header)) && write(&file, records, snapshot->count * sizeof(Record)) &&
        seek(&file, 0) && write(&file, snapshot, sizeof(*snapshot));
    return close(&file) && ok;
}

void trace_export(void)
{
    uint32_t n = __atomic_load_n(&count, __ATOMIC_ACQUIRE);
    if (!n || !claim(&export_busy))
        return;
    uint32_t lost = __atomic_load_n(&dropped, __ATOMIC_RELAXED);
    if (n != exported || lost != exported_drops) {
        Header snapshot = {.magic = LOG_MAGIC, .version = VERSION, .record_bytes = sizeof(Record),
                           .capacity = CAPACITY, .count = n, .dropped = lost,
                           .crc = crc32((const unsigned char *)records, n * sizeof(Record))};
        if (export(&snapshot)) {
            exported = n;
            exported_drops = lost;
        }
    }
    release(&export_busy);
}

#ifdef TRACE_AREA
/* Keep only the first frame and first Y write per profile and display.
 * The frame and job descriptors are read-only. Never map the pixel data. */
static unsigned seen_preview, seen_plane;

static unsigned active_profile(void)
{
    unsigned profile = word(TRACE_AREA, 0);
    if (word(TRACE_ENABLE, 0) != 1 || profile > 3 || word(0xa24e1e00, 0))
        return 0;
    return profile;
}

static int first_sample(unsigned *seen, unsigned profile, unsigned output, unsigned variant)
{
    unsigned bit = 1u << (profile + (output == 4 ? 4 : 0) + 8 * variant);
    if (__atomic_load_n(seen, __ATOMIC_RELAXED) & bit)
        return 0;
    return !(__atomic_fetch_or(seen, bit, __ATOMIC_RELAXED) & bit);
}

void trace_preview(unsigned y_offset, unsigned uv_offset, unsigned frame, unsigned driver)
{
    unsigned profile = active_profile();
    if (!profile)
        return;
    unsigned output = word(0xa181c764, 0), mode = word(0xa1815cdc, 0) & 255;
    if (!first_sample(&seen_preview, profile, output, mode != 9))
        return;
    Record entry = {.kind = 5, .site = 0x1023b83a, .context = profile, .job = frame,
                    .input = driver, .output = output, .destination = y_offset,
                    .length = uv_offset, .related = word(0xa24e3044, 0)};
    if (descriptor(frame, 0xf0)) {
        entry.flags = word(frame, 0) & 255;
        entry.y = word(frame, 0xe8);
        entry.chroma = word(frame, 0xec);
    }
    Record status = {.kind = 8, .site = entry.site, .context = profile, .job = frame,
                     .output = output, .flags = mode, .related = entry.related,
                     .geometry = word(0xa1821394, 0), .extra0 = word(0xa201d510, 0) & 255,
                     .extra1 = word(0xa201d65a, 0) & 255};
    status.input = word(0xa181f91c, 0);
    if (descriptor(status.input, 12))
        status.strides = word(status.input, 8);
    if (descriptor(driver, 36)) {
        status.y = word(driver, 0) & 255;
        status.chroma = word(driver, 16);
        if (status.chroma == 0xa1801234 || status.chroma == 0xa1801250)
            status.destination = word(status.chroma, 4);
        unsigned geometry = word(driver, 32);
        if (descriptor(geometry, 0x24c)) {
            entry.geometry = word(geometry, 0x23c);
            entry.strides = word(geometry, 0x244);
            entry.extra0 = word(geometry, 0x240);
            entry.extra1 = word(geometry, 0x248);
        }
    }
    append(&entry);
    append(&status);
}

void trace_plane(unsigned controller, unsigned plane, unsigned lr, unsigned address, unsigned bank)
{
    unsigned profile = active_profile();
    if (!profile || plane)
        return;
    unsigned output = word(0xa181c764, 0), mode = word(0xa1815cdc, 0) & 255;
    if (!first_sample(&seen_plane, profile, output, mode != 9))
        return;
    Record entry = {.kind = 6, .site = 0x10241698, .context = profile, .job = lr,
                    .input = controller, .output = output, .y = address,
                    .length = bank, .extra1 = mode, .flags = word(0xa1821394, 0), .related = word(0xa24e3044, 0)};
    if (descriptor(controller, 8))
        entry.extra0 = word(controller, 4);
    append(&entry);
}

void trace_still(unsigned job, unsigned context, unsigned index)
{
    unsigned profile = active_profile();
    if (!profile || !descriptor(job, 0x40) || !descriptor(context, 0x194))
        return;
    Record entry = {.kind = 7, .site = 0x10124a3e, .context = context, .job = job,
                    .input = profile, .output = index, .y = word(job, 0x1c),
                    .chroma = word(job, 0x20), .geometry = word(job, 0x24),
                    .strides = word(job, 0x28), .flags = word(context, 0x190),
                    .related = word(context, 0x170), .extra0 = word(job, 0x38),
                    .extra1 = word(job, 0x3c)};
    append(&entry);
}

/* Record the constructor even when the primary size hook is bypassed. */
static void trace_shot(unsigned site, unsigned job, unsigned ctx, unsigned argument, unsigned caller)
{
    unsigned profile = active_profile();
    if (!profile || !descriptor(ctx, 0x2814))
        return;
    Record entry = {.kind = 9, .site = site, .context = ctx, .job = job, .input = profile,
                    .output = caller, .y = argument,
                    .chroma = word(ctx, 0) & 255, .destination = word(ctx, 0x70),
                    .length = word(ctx, 0x88) & 255, .geometry = word(ctx, 0x2538) & 255,
                    .strides = (word(ctx, 0x2810) >> 8) & 255, .flags = word(ctx, 0x190),
                    .related = word(ctx, 0x170),
                    .extra0 = word(0xa24e325c, 0), .extra1 = (word(0xa24e326c, 0) & 255) | ((word(0xa24e3270, 0) & 255) << 8) |
                              ((word(0xa24e3274, 0) & 255) << 16)};
    append(&entry);
}

void trace_still_entry(unsigned job, unsigned context, unsigned arg, unsigned unused, unsigned caller)
{
    (void)unused;
    trace_shot(0x10124458, job, context, arg, caller);
}

void trace_secondary(unsigned job, unsigned context, unsigned arg, unsigned unused, unsigned caller)
{
    (void)arg;
    (void)unused;
    trace_shot(0x10124c5a, job, context, 0, caller);
}
#endif
