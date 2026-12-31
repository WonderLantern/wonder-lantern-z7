/* Plain-text configuration for ABI 8. */
#define CONFIG_LIMIT 1536
static int capture_busy(void)
{
    return *(volatile const uint32_t *)Z7_FULL_PRESS ||
           FW(unsigned (*)(void), Z7_RELEASE_REQUESTS)();
}

/* Before activation only config_load runs. Afterwards BUSY owns this buffer. */
extern char config_buffer[1600];
_Static_assert(CONFIG_LIMIT + 1 <= sizeof(config_buffer), "configuration scratch overflow");
#define PRESET_FIELD 20
#ifdef Z7_XPAN_AREA
#define CONFIG_FIELDS 23
#define XPAN_AREA (*(volatile unsigned *)Z7_XPAN_AREA)
#define XPAN_PENDING (*(volatile unsigned *)(Z7_XPAN_AREA + 4))
#else
#ifdef Z7_HPP
#define CONFIG_FIELDS 23
#else
#define CONFIG_FIELDS 22
#endif
#endif
#define CONFIG_RETRIES SETTINGS[12]
#define CONFIG_DEFERRED SETTINGS[13]
#define CONFIG_READY SETTINGS[14]
enum { BUSY = 1, DIRTY = 2 };
#include "night_display.h"
#ifdef Z7_HPP
#include "release.h"
#define F2_MAX 3
#else
#define F2_MAX 2
#endif
#ifdef Z7_XPAN_AREA
#define MORE_AREAS SETTINGS[Z7_WIFI_5GHZ_SLOT + 3]
#define CROP_BACKEND (XPAN_AREA == 1 ? 4u : XPAN_AREA == 3 ? 1u : 0u)
#define XPAN_WORD(a) (*(volatile const uint32_t *)(uintptr_t)(a))
#define XPAN_BYTE(a) (*(volatile const uint8_t *)(uintptr_t)(a))

/* Nikon reads the row count before the photo page's enter callback. */
static void sync_area_menu(void)
{
    if (!MORE_AREAS) {
        XPAN_AREA = 0;
        XPAN_PENDING = 0;
    }
    *(volatile unsigned *)0xa1833e34 = MORE_AREAS ? Z7_AREA_META : 0xa1876008;
}

#include "area.h"
#ifndef Z7_XPAN_OBSERVE
#include "crop_preview.h"
#endif
#else
#include "xpan.h"
#endif
#define CONTROLS_BASE 20
#define WIFI_5GHZ_FIELD 17

static const struct {
    char key[24];
    unsigned max;
} fields[] = {
    {"grid", 4}, {"focal_length", 2}, {"iso_double_click", 1},
    {"af_on", 2}, {"wide_area_detection", 1}, {"custom_af_areas", 1},
    {"c1_shape", 134}, {"c2_shape", 134}, {"subject_detection", 3},
    {"stock_subject_mode", 3}, {"swap_quality", 1}, {"swap_flash", 1},
    {"swap_focus", 1}, {"fn1_press", F2_MAX}, {"fn2_press", F2_MAX}, {"sub_selector_press", F2_MAX}, {"f2_optimization", 1},
    {"wifi_5ghz", 1}, {"red_night", 1}, {"starlight_view", 1},
    {"custom_af_preset", 2},
#ifdef Z7_XPAN_AREA
    {"more_image_areas", 1}, {"xpan_area", 3},
#else
    {"xpan", 1},
#endif
#ifdef Z7_HPP
    {"burst_hpp", 1},
#endif
};

static void collect(unsigned values[CONFIG_FIELDS])
{
    unsigned af = FW(unsigned (*)(void), (uintptr_t)af_pack)();
#ifdef Z7_XPAN_AREA
    values[21] = MORE_AREAS;
    values[22] = XPAN_AREA;
#else
    values[21] = XPAN;
#endif
#ifdef Z7_HPP
    values[22] = RELEASE->enabled;
#endif
    values[0] = SETTINGS[0];
    values[1] = SETTINGS[1] ? SETTINGS[1] - 0xb0 : 0;
    values[2] = SETTINGS[2] != 0;
    values[3] = SETTINGS[3] ? SETTINGS[3] - AF_ON_CONTINUOUS + 1 : 0;
    values[4] = SETTINGS[9];
    values[5] = (af >> 16) & 1;
    values[PRESET_FIELD] = (af >> 17) & 3;
    values[6] = af & 255;
    values[7] = (af >> 8) & 255;
    values[8] = (af >> 19) & 3;
    values[9] = (af >> 21) & 3;
    for (unsigned i = 10; i < WIFI_5GHZ_FIELD; ++i)
        values[i] = SETTINGS[CONTROLS_BASE + i - 10];
    for (unsigned i = WIFI_5GHZ_FIELD; i < PRESET_FIELD; ++i)
        values[i] = SETTINGS[Z7_WIFI_5GHZ_SLOT + i - WIFI_5GHZ_FIELD];
}

static void apply(const unsigned v[CONFIG_FIELDS])
{
#ifdef Z7_XPAN_AREA
    MORE_AREAS = v[21];
    XPAN_AREA = v[22];
    sync_area_menu();
#else
    XPAN = v[21];
#endif
#ifdef Z7_HPP
    if (!v[22] && RELEASE->active)
        hpp_apply(3);
    RELEASE->enabled = v[22];
#endif
    SETTINGS[0] = v[0];
    SETTINGS[1] = v[1] ? 0xb0 + v[1] : 0;
    SETTINGS[2] = v[2] ? 0xb75a : 0;
    SETTINGS[3] = v[3] ? AF_ON_CONTINUOUS - 1 + v[3] : 0;
    SETTINGS[9] = v[4];
    FW(void (*)(unsigned), (uintptr_t)af_restore)(v[6] | (v[7] << 8) | (v[5] << 16)
                                                  | (v[PRESET_FIELD] << 17) | (v[8] << 19) | (v[9] << 21));
    for (unsigned i = 10; i < WIFI_5GHZ_FIELD; ++i)
        SETTINGS[CONTROLS_BASE + i - 10] = v[i];
    for (unsigned i = WIFI_5GHZ_FIELD; i < PRESET_FIELD; ++i)
        SETTINGS[Z7_WIFI_5GHZ_SLOT + i - WIFI_5GHZ_FIELD] = v[i];
}

static int read_config(File *file, char data[CONFIG_LIMIT + 1], unsigned *size)
{
    *size = 0;
    return FW(Read, 0x102D86D8)(file, data, CONFIG_LIMIT + 1, size) == SUCCESS
        && *size <= CONFIG_LIMIT;
}

static int space(char c)
{
    return c == ' ' || c == '\t' || c == '\r';
}

static void parse(const char *data, unsigned size, unsigned v[CONFIG_FIELDS])
{
    const char *end = data + size;
    if (size >= 3 && (uint8_t)data[0] == 0xef && (uint8_t)data[1] == 0xbb && (uint8_t)data[2] == 0xbf)
        data += 3;
    while (data < end) {
        const char *line = data;
        while (data < end && *data != '\n')
            ++data;
        const char *stop = data;
        if (data < end)
            ++data;
        while (line < stop && space(*line))
            ++line;
        for (unsigned i = 0; i < CONFIG_FIELDS; ++i) {
            const char *key = fields[i].key, *p = line;
            while (*key && p < stop && *key == *p) {
                ++key;
                ++p;
            }
            if (*key)
                continue;
            while (p < stop && space(*p))
                ++p;
            if (p == stop || *p++ != '=')
                continue;
            while (p < stop && space(*p))
                ++p;
            unsigned value = 0, digits = 0;
            while (p < stop && *p >= '0' && *p <= '9' && value <= fields[i].max) {
                value = value * 10 + (unsigned)(*p++ - '0');
                ++digits;
            }
            while (p < stop && space(*p))
                ++p;
            if (digits && value <= fields[i].max && (i || value != 3) && (p == stop || *p == '#'))
                v[i] = value;
            break;
        }
    }
}

/* Never write session defaults over an existing file we could not read.
 * Retry only on the GUI task, and stop on an uncertain close. */
static unsigned restore_text(void)
{
    File file;
    char *data = config_buffer;
    static const unsigned char defaults[CONFIG_FIELDS] = {[0]=1, [6]=13, [7]=6, [16]=1};
    unsigned size, values[CONFIG_FIELDS];
    configure_file(&file, config_path);
    if (FW(Open, 0x102D8566)(&file, 0, 0) != SUCCESS) {
        if (file.handle >= 0 && !close_file(&file))
            CONFIG_RETRIES = 0;
        return 0;
    }
    int ok = read_config(&file, data, &size);
    if (!close_file(&file)) {
        CONFIG_RETRIES = 0;
        return 0;
    }
    if (!ok || (!size && CONFIG_RETRIES))
        return 0;
    for (unsigned i = 0; i < CONFIG_FIELDS; ++i)
        values[i] = defaults[i];
    parse(data, size, values);
    if (CONFIG_DEFERRED) {
        unsigned live[CONFIG_FIELDS];
        collect(live);
        for (unsigned i = 0; i < CONFIG_FIELDS; ++i) {
            if (live[i] != defaults[i])
                values[i] = live[i];
        }
    }
    apply(values);
    CONFIG_READY = 1;
    CONFIG_RETRIES = 0;
    if (RED_NIGHT)
        refresh_lcd(1);
    return 1;
}

__attribute__((section(".text.config_load"))) void config_load(void)
{
    SETTINGS[0] = 1;
    SETTINGS[26] = 1;
    SETTINGS[Z7_WIFI_5GHZ_SLOT] = RED_NIGHT = STARLIGHT = 0;
    FW(void (*)(unsigned), (uintptr_t)af_restore)(13u | (6u << 8));
    CONFIG_RETRIES = 16;
    if (!capture_busy())
        restore_text();
}

static unsigned format(char *out, const unsigned v[CONFIG_FIELDS])
{
    char *p = out;
    for (unsigned i = 0; i < CONFIG_FIELDS; ++i) {
        const char *key = fields[i].key;
        while (*key)
            *p++ = *key++;
        *p++ = '=';
        if (v[i] >= 100)
            *p++ = '0' + v[i] / 100;
        if (v[i] >= 10)
            *p++ = '0' + v[i] / 10 % 10;
        *p++ = '0' + v[i] % 10;
        *p++ = '\n';
    }
    return p - out;
}

static void save_text(void)
{
    File file;
    char *data = config_buffer;
    unsigned values[CONFIG_FIELDS], previous, position = ~0u, written = 0;
    configure_file(&file, config_path);
    if (FW(Open, 0x102D8566)(&file, 2, 0) != SUCCESS) {
        if (file.handle >= 0)
            close_file(&file);
        return;
    }
    if (read_config(&file, data, &previous)) {
        collect(values);
        unsigned size = format(data, values);
        /* Nikon's existing-file mode keeps its length. Blank the old suffix. */
        while (size < previous)
            data[size++] = '\n';
        if (FW(Seek, 0x102D86E6)(&file, 0, 0, &position) != 1 || position ||
            FW(Write, 0x1027C048)(file.handle, data, size, &written) || written != size)
            SETTINGS[8] = 1;
    }
    close_file(&file);
}

__attribute__((section(".text.config_save"))) void config_save(void)
{
#ifdef Z7_XPAN_AREA
    sync_area_menu();
#endif
    if (capture_busy()) {
        __atomic_fetch_or(&SETTINGS[11], DIRTY, __ATOMIC_RELEASE);
        return;
    }
    if (__atomic_fetch_or(&SETTINGS[11], BUSY | DIRTY, __ATOMIC_ACQ_REL) & BUSY)
        return;
    __atomic_exchange_n(&SETTINGS[11], BUSY, __ATOMIC_ACQ_REL);
    if (!CONFIG_READY && !SETTINGS[8]) {
        CONFIG_DEFERRED = 1;
        if (!CONFIG_RETRIES)
            CONFIG_RETRIES = 1;
    } else if (!SETTINGS[8])
        save_text();
    /* A concurrent request stays dirty for the next GUI tick. */
    __atomic_fetch_and(&SETTINGS[11], ~BUSY, __ATOMIC_RELEASE);
}

unsigned config_retry(void)
{
    if (capture_busy())
        return 0;
    if (__atomic_load_n(&SETTINGS[11], __ATOMIC_ACQUIRE) == DIRTY)
        config_save();
#ifdef Z7_XPAN_AREA
    // Let the selector finish previewing. The i key can still roll back.
    if (!REMOVED && XPAN_PENDING &&
        !(XPAN_BYTE(0xa1815cdc) == 13 && XPAN_BYTE(0xa18298b8) == 1 &&
          XPAN_BYTE(0xa20235a8) == 3)) {
        XPAN_PENDING = 0;
        config_save();
    }
#endif
    uint32_t idle = 0;
    if (!CONFIG_RETRIES || !__atomic_compare_exchange_n(&SETTINGS[11], &idle, BUSY, 0,
                                                        __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
        return 0;
    --CONFIG_RETRIES;
    unsigned restored = restore_text();
    unsigned pending = __atomic_exchange_n(&SETTINGS[11], 0, __ATOMIC_ACQ_REL);
    if ((pending & DIRTY) || (restored && CONFIG_DEFERRED)) {
        CONFIG_DEFERRED = 0;
        config_save();
    }
    return restored;
}
