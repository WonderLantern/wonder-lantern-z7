/* Settings storage for the authenticated card module. */
#include <stdint.h>

#define FW(type, address) ((type)(uintptr_t)((address) | 1))
#define FILE_MAGIC 0x3143375au
#ifdef Z7_CARD_AF_SETTINGS
extern const unsigned char af_pack[], af_restore[];
#endif
#define SUCCESS 0x04390080
#define SETTINGS ((volatile uint32_t *)(uintptr_t)Z7_SETTINGS)
#define STOCK_GRID (*(volatile uint32_t *)0xA24F182Cu)
#define WIDE_AREA_AF_INDEX 9
#define WIDE_AREA_AF_BIT 19
#define AF_ON_CENTER_BIT 20
#define AF_ON_CONTINUOUS_BIT 17
#define AF_ON_CONTINUOUS 0xc76d
#define AF_ON_CENTER 0xc76e

typedef struct {
    uint32_t magic, generation, choices, crc;
} Slot;

typedef struct {
    const char *path;
    uint32_t mode;
    int handle;
    uint32_t rest[9];
} File;

typedef int (*Open)(File *, unsigned, unsigned);
typedef int (*Close)(File *);
typedef int (*Read)(File *, void *, unsigned, unsigned *);
typedef int (*Seek)(File *, unsigned, unsigned, unsigned *);
typedef int (*Write)(int, const void *, unsigned, unsigned *);

static void configure_file(File *f, const char *path)
{
    uint32_t *words = (uint32_t *)f;
    for (unsigned i = 0; i < sizeof(*f) / sizeof(*words); ++i)
        words[i] = 0;
    f->path = path;
    f->handle = -1;
}

static int close_file(File *f)
{
    int result = FW(Close, 0x102D85F2)(f);
    if (result != SUCCESS)
        SETTINGS[8] = 1;
    return result == SUCCESS;
}

#ifndef Z7_CARD_AF_SETTINGS
static const char menu_path[] = "A:\\Z7MENU.DAT";

static uint32_t crc(const Slot *s)
{
    const uint32_t words[] = {s->magic, s->generation, s->choices};
    uint32_t value = ~0u;
    for (unsigned i = 0; i < 3; ++i) {
        value ^= words[i];
        for (unsigned bit = 0; bit < 32; ++bit)
            value = (value >> 1) ^ ((value & 1) ? 0xedb88320u : 0);
    }
    return ~value;
}

static int valid(const Slot *s)
{
    unsigned grid = s->choices & 255, focal = (s->choices >> 8) & 255;
    return s->magic == FILE_MAGIC && s->crc == crc(s)
        && (grid <= 2 || grid == 4 || grid == 255)
        && (focal == 0 || focal == 0xb1 || focal == 0xb2)
        && !(s->choices >> (AF_ON_CENTER_BIT + 1))
        && !((s->choices & (1u << AF_ON_CENTER_BIT)) && (s->choices & (1u << AF_ON_CONTINUOUS_BIT)));
}

static int newest(const Slot *s)
{
    int a = valid(s), b = valid(s + 1);
    if (!a && !b)
        return -1;
    return b && (!a || (int32_t)(s[1].generation - s[0].generation) > 0);
}

/* Require the pre-created, exact-size file. A different length never gets overwritten. */
static int read_slots(File *f, Slot *slots)
{
    struct { Slot slots[2]; uint32_t extra; } data;
    unsigned size = 0;
    if (FW(Read, 0x102D86D8)(f, &data, sizeof(data.slots) + 1, &size) != SUCCESS
        || size != sizeof(data.slots))
        return 0;
    for (unsigned i = 0; i < 2; ++i)
        slots[i] = data.slots[i];
    return 1;
}

__attribute__((section(".text.config_load"))) void config_load(void)
{
    File file;
    Slot slots[2];
    uint32_t choices = 255;
    int selected = -1;

    configure_file(&file, menu_path);
    if (FW(Open, 0x102D8566)(&file, 0, 0) == SUCCESS) {
        int read_ok = read_slots(&file, slots);
        if (close_file(&file) && read_ok)
            selected = newest(slots);
    } else if (file.handle >= 0) {
        close_file(&file);
    }
    if (selected >= 0) {
        choices = slots[selected].choices;
        SETTINGS[5] = slots[selected].generation;
        SETTINGS[6] = choices;
        SETTINGS[7] = 1;
    }

    unsigned grid = choices & 255;
#ifdef Z7_FIRMWARE_MENU
    SETTINGS[0] = grid == 255 ? 1 : grid;
#else
    unsigned original = STOCK_GRID;
    SETTINGS[0] = grid != 255 ? grid : original == 1 || original == 2 || original == 4 ? original : 0;
#endif
    SETTINGS[1] = (choices >> 8) & 255;
    SETTINGS[2] = choices & (1u << 16) ? 0xb75a : 0;
    SETTINGS[3] = choices & (1u << AF_ON_CENTER_BIT) ? AF_ON_CENTER :
                  choices & (1u << AF_ON_CONTINUOUS_BIT) ? AF_ON_CONTINUOUS : 0;
    SETTINGS[4] = choices & (1u << 18) ? 0xbd62 : 0;
    SETTINGS[WIDE_AREA_AF_INDEX] = (choices >> WIDE_AREA_AF_BIT) & 1u;
}

__attribute__((section(".text.config_save"))) void config_save(void)
{
    File file;
    Slot slots[2];
    unsigned position = ~0u, count = 0;
    const uint32_t magic = FILE_MAGIC;
    uint32_t choices = SETTINGS[0] | (SETTINGS[1] << 8) |
        ((SETTINGS[2] != 0) << 16) | ((SETTINGS[3] == AF_ON_CONTINUOUS) << AF_ON_CONTINUOUS_BIT) |
        ((SETTINGS[4] != 0) << 18) | ((SETTINGS[WIDE_AREA_AF_INDEX] != 0) << WIDE_AREA_AF_BIT) |
        ((SETTINGS[3] == AF_ON_CENTER) << AF_ON_CENTER_BIT);
    if (SETTINGS[8] || !SETTINGS[7] || choices == SETTINGS[6])
        return;
    configure_file(&file, menu_path);
    // Nikon uses mode 2 for an existing read/write file.
    if (FW(Open, 0x102D8566)(&file, 2, 0) != SUCCESS) {
        if (file.handle >= 0)
            close_file(&file);
        return;
    }
    int index = read_slots(&file, slots) ? newest(slots) : -1;

    if (index < 0 || slots[index].generation != SETTINGS[5] || slots[index].choices != SETTINGS[6]) {
        close_file(&file);
        return;
    }
    unsigned offset = (1 - index) * sizeof(Slot);
    Slot pending = {magic, SETTINGS[5] + 1, choices, 0};

    pending.crc = crc(&pending);
    int written = FW(Seek, 0x102D86E6)(&file, offset, 0, &position) == 1 && position == offset
        && FW(Write, 0x1027C048)(file.handle, &pending, sizeof(pending), &count) == 0
        && count == sizeof(pending);
    if (close_file(&file) && written) {
        // Confirm the committed slot on a new handle before changing the snapshot.
        configure_file(&file, menu_path);
        if (FW(Open, 0x102D8566)(&file, 0, 0) == SUCCESS) {
            int read_ok = read_slots(&file, slots);
            if (close_file(&file) && read_ok && newest(slots) == 1 - index &&
                slots[1 - index].generation == pending.generation && slots[1 - index].choices == choices) {
                SETTINGS[5] = pending.generation;
                SETTINGS[6] = choices;

            }
        } else if (file.handle >= 0) {
            close_file(&file);
        }
    }
}

#else
static const char config_path[] = "A:\\Z7CONFIG.DAT";
#include "card_config_text.h"
#endif

#ifdef Z7_HOLD_STATE
#include "frame_hold.h"
#endif

#ifdef Z7_OG_SHADOW
#include "open_gate.h"
#endif
