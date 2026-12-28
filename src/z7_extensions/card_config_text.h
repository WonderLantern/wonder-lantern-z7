/* Plain-text configuration for ABI 7. */
#define CONFIG_LIMIT 1536
#define PRESET_FIELD 21
#define CONFIG_FIELDS 22
#define CONFIG_RETRIES SETTINGS[12]
#define CONFIG_DEFERRED SETTINGS[13]
#define CONFIG_READY SETTINGS[14]
enum { BUSY = 1, DIRTY = 2 };
#include "night_display.h"
#include "xpan.h"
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
    {"swap_focus", 1}, {"fn1_press", 2}, {"fn2_press", 2}, {"sub_selector_press", 2}, {"f2_optimization", 1},
    {"wifi_5ghz", 1}, {"red_night", 1}, {"starlight_view", 1}, {"xpan", 1},
    {"custom_af_preset", 2},
};

static void collect(unsigned values[CONFIG_FIELDS])
{
    unsigned af = FW(unsigned (*)(void), (uintptr_t)af_pack)();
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
    char data[CONFIG_LIMIT + 1];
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
    SETTINGS[Z7_WIFI_5GHZ_SLOT] = RED_NIGHT = STARLIGHT = XPAN = 0;
    FW(void (*)(unsigned), (uintptr_t)af_restore)(13u | (6u << 8));
    CONFIG_RETRIES = 16;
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
    char data[CONFIG_LIMIT + 1];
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
    if (__atomic_fetch_or(&SETTINGS[11], BUSY | DIRTY, __ATOMIC_ACQ_REL) & BUSY)
        return;
    do {
        __atomic_exchange_n(&SETTINGS[11], BUSY, __ATOMIC_ACQ_REL);
        if (!CONFIG_READY && !SETTINGS[8]) {
            CONFIG_DEFERRED = 1;
            if (!CONFIG_RETRIES)
                CONFIG_RETRIES = 1;
        }
        else if (!SETTINGS[8])
            save_text();
        uint32_t expected = BUSY;
        if (__atomic_compare_exchange_n(&SETTINGS[11], &expected, 0, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
            return;
    } while (1);
}

unsigned config_retry(void)
{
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
