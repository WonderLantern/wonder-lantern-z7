/* Z7 C 3.80 ARM926 hotspot adapter. Native handlers still own the BSS. */
#include <stdint.h>

#define FW(address, type) ((type)(uintptr_t)((address) | 1u))
#define RADIO_STATE (*(volatile uint32_t *)0xa12007f0)
typedef int (*Handler)(unsigned, uint32_t *);
typedef int (*Iovar)(const char *, void *, unsigned, unsigned, unsigned);
#define iovar FW(0xa10bf28a, Iovar)
#define up FW(0xa10bf4e4, int (*)(unsigned, unsigned))
#define set_band FW(0xa10b425e, int (*)(unsigned))
#define get_band FW(0xa10b4280, int (*)(unsigned *))
#define set_country FW(0xa10b0fa6, int (*)(const char *, unsigned, int))
#define set_channel FW(0xa10afab0, int (*)(unsigned))
#define get_channel FW(0xa10c0332, int (*)(uint16_t *, unsigned, unsigned))

struct Radio {
    unsigned pending;
    unsigned band;
    uint16_t channel;
    unsigned country[3];
};

static int country_io(unsigned value[3], unsigned setting)
{
    const uint32_t name[] = {0x6e756f63, 0x00797274}; /* country */
    return iovar((const char *)name, value, 12, setting, 0);
}

static int restore(struct Radio *radio)
{
    int error = up(0, 0);
    if (!error) {
        /* The native country helper expects the band to be unlocked. */
        error = set_band(0);
        error |= country_io(radio->country, 1);
        error |= set_band(radio->band);
    }
    error |= up(1, 0);
    if (!error && radio->channel)
        error = set_channel(radio->channel);
    if (!error)
        radio->pending = 0;
    return error;
}

static unsigned select_channel(void)
{
    /* Broadcom chanspecs iovar: band=5 GHz, width=20 MHz. Use only a
       driver-listed, non-DFS primary from this US configuration. */
    const uint32_t name[] = {0x6e616863, 0x63657073, 0x73}; /* chanspecs */
    uint32_t list[103];
    for (unsigned i = 0; i < 103; ++i)
        ((volatile uint32_t *)list)[i] = 0;
    list[0] = 0xd000;
    list[1] = 100u << 16;
    if (iovar((const char *)name, list, 410, 0, 0) || list[0] > 100)
        return 0;
    for (unsigned i = 1; i <= list[0]; ++i) {
        unsigned spec = list[i], channel = spec & 255;
        if ((spec & ~255u) == 0xd000 &&
            ((channel >= 36 && channel <= 48 && !(channel % 4)) ||
             (channel >= 149 && channel <= 165 && channel % 4 == 1)))
            return spec;
    }
    return 0;
}

static unsigned prepare(struct Radio *radio)
{
    unsigned band;
    uint16_t actual = 0;
    const uint32_t us = 0x5355;
    radio->country[0] = radio->country[1] = radio->country[2] = 0;
    if (get_band(&radio->band) || radio->band > 3 ||
        country_io(radio->country, 0) || get_channel(&radio->channel, 0, 0))
        return 0;
    radio->pending = 1;
    int error = up(0, 0);
    if (!error)
        error = set_band(0) || set_country((const char *)&us, 2, -1) || set_band(1);
    error |= up(1, 0);
    if (error || get_band(&band) || band != 1)
        return 0;

    unsigned selected = select_channel();
    if (!selected || set_channel(selected) || get_channel(&actual, 0, 0) || actual != selected)
        return 0;
    return selected & 255;
}

static int reject(Handler original, unsigned event)
{
    uint32_t failed[2] = {~0u, 0};
    return original(event, failed);
}

__attribute__((used)) int ap_start(unsigned event, uint32_t *request, volatile uint32_t *control)
{
    Handler original = FW(0xa1071742, Handler);
    struct Radio *radio = (void *)(control + 16);
    if (request[0] == ~0u || RADIO_STATE != 1)
        return original(event, request);
    if (radio->pending && restore(radio))
        return reject(original, event);
    if (*control != 1)
        return original(event, request);

    uint8_t *config = (void *)(uintptr_t)request[1];
    unsigned i = 0;
    while (i <= 64 && config[0x2c + i])
        ++i;
    if (i > 64)
        return original(event, request);
    unsigned channel = prepare(radio);
    if (!channel)
        return radio->pending && restore(radio) ? reject(original, event) :
                                                 original(event, request);

    uint8_t saved_channel = config[0], saved_ht = config[0x7d];
    config[0] = channel;
    config[0x7d] = 0;
    int result = original(event, request);
    config[0] = saved_channel;
    config[0x7d] = saved_ht;
    if (RADIO_STATE != 2)
        restore(radio);
    return result;
}

__attribute__((used)) int ap_stop(unsigned event, uint32_t *request, volatile uint32_t *control)
{
    struct Radio *radio = (void *)(control + 16);
    int result = FW(0xa1071994, Handler)(event, request);
    if (request[0] != ~0u && RADIO_STATE == 1 && radio->pending)
        restore(radio);
    return result;
}

__attribute__((used)) int radio_stop(unsigned event, uint32_t *request, volatile uint32_t *control)
{
    struct Radio *radio = (void *)(control + 16);
    int result = FW(0xa1071512, Handler)(event, request);
    if (request[0] != ~0u && RADIO_STATE == 0)
        radio->pending = 0;
    return result;
}
