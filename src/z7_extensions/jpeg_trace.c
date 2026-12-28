/* Metadata-only diagnostic for the original Z7 C 3.80 still JPEG path. */
#include <stdint.h>

#define CAPACITY 64u
#define LOG_MAGIC 0x474c375au /* Z7LG */
#define VERSION 1u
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
