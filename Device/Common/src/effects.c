/* effects.c - LED effects of the Copilot Status LED (pure C, integer only). */
#include "effects.h"

#define BREATHE_MIN_LEVEL   20      /* ~8 % of full brightness */

/* Single status LED (fx_mono_level). Times in ms, levels are PWM duty. */
#ifndef MONO_HEARTBEAT_MS
#define MONO_HEARTBEAT_MS   5000    /* working: one slow breath */
#endif
#ifndef MONO_HEARTBEAT_PEAK
#define MONO_HEARTBEAT_PEAK 64      /* working: looks about half as bright as 255 */
#endif
#ifndef MONO_ATTENTION_MS
#define MONO_ATTENTION_MS   1000    /* attention: on, then as long off */
#endif
#ifndef MONO_FLASH_MS
#define MONO_FLASH_MS       100     /* error: each of the two flashes */
#endif
#ifndef MONO_FLASH_GAP_MS
#define MONO_FLASH_GAP_MS   200     /* error: dark time between the flashes */
#endif
#ifndef MONO_PAUSE_MS
#define MONO_PAUSE_MS       2000    /* error: dark time after the pair */
#endif
#if MONO_HEARTBEAT_PEAK < 1 || MONO_HEARTBEAT_PEAK > 255
#error "MONO_HEARTBEAT_PEAK must be 1..255"
#endif
#if MONO_HEARTBEAT_MS < 1 || MONO_ATTENTION_MS < 1 || MONO_FLASH_MS < 1 || \
    MONO_FLASH_GAP_MS < 0 || MONO_PAUSE_MS < 0
#error "MONO_*_MS times must not be negative, periods must be at least 1"
#endif

/* Spinner: level of the head and of the LEDs behind it (linear light). */
static const uint8_t spinner_tail[] = {255, 96, 32, 8, 0};
#define SPINNER_LEDS        (sizeof(spinner_tail) - 1)  /* head + 3 tail LEDs */

uint8_t fx_normalize_effect(uint8_t effect)
{
    return effect > FX_SPINNER ? FX_SOLID : effect;
}

uint8_t fx_is_animated(uint8_t effect)
{
    return effect >= FX_BLINK && effect <= FX_SPINNER;
}

/* base - speed * step, but not below min: higher speed = shorter period. */
static uint16_t speed_period(uint16_t base, uint8_t step, uint8_t speed, uint16_t min)
{
    uint16_t dec = (uint16_t)speed * step;
    return (uint16_t)(dec + min) < base ? (uint16_t)(base - dec) : min;
}

uint16_t fx_period_ms(uint8_t effect, uint8_t speed)
{
    switch (effect) {
    case FX_BLINK:
    case FX_SPINNER:
        return speed_period(2000, 6, speed, 200);
    case FX_BREATHE:
        return speed_period(4000, 12, speed, 500);
    default:
        return 0;
    }
}

uint8_t fx_look_from_report(look_t *look, const uint8_t *report, uint8_t max_bri)
{
    if (report[0] != FX_CMD_SET_LOOK)
        return 0;
    look->effect = fx_normalize_effect(report[1]);
    look->r = report[2];
    look->g = report[3];
    look->b = report[4];
    look->bri = report[5] > max_bri ? max_bri : report[5];
    look->speed = report[6];
    return 1;
}

void fx_status_report(uint8_t *report, const look_t *look, uint8_t num_leds)
{
    report[0] = 'C';
    report[1] = 'S';
    report[2] = FX_PROTOCOL_VERSION;
    report[3] = FX_FIRMWARE_MAJOR;
    report[4] = FX_FIRMWARE_MINOR;
    report[5] = num_leds;
    report[6] = look->effect;
    report[7] = look->bri;
}

/* v * (s + 1) / 256, so s = 255 keeps v unchanged. */
static uint8_t scale8(uint8_t v, uint8_t s)
{
    return (uint8_t)(((uint16_t)v * (uint16_t)(s + 1u)) >> 8);
}

/* Colour channel scaled by brightness and effect level. Like FastLED's
 * "video" scaling a lit channel never rounds down to 0, so very dim looks
 * stay visible. */
static uint8_t channel(uint8_t c, uint8_t bri, uint8_t level)
{
    uint8_t v;

    if (c == 0 || bri == 0 || level == 0)
        return 0;
    v = scale8(scale8(c, bri), level);
    return v ? v : 1;
}

static void set_led(uint8_t *px, const look_t *look, uint8_t level)
{
    px[0] = channel(look->g, look->bri, level);
    px[1] = channel(look->r, look->bri, level);
    px[2] = channel(look->b, look->bri, level);
}

static void render_spinner(const look_t *look, uint16_t phase, uint16_t period,
                           uint8_t *grb, uint8_t n)
{
    /* Head position in 1/256 LED steps. The head cross-fades into the next
     * LED, so the motion stays smooth even on a small ring. */
    uint32_t pos = (uint32_t)phase * (uint16_t)((uint16_t)n << 8) / period;
    uint8_t frac = (uint8_t)pos;
    uint8_t d = (uint8_t)(pos >> 8);    /* how far LED k is behind the head */
    uint8_t k;

    for (k = 0; k < n; k++) {
        uint8_t level = 0;

        if (d < SPINNER_LEDS)
            level = (uint8_t)(((uint16_t)spinner_tail[d] * (uint16_t)(256 - frac) +
                               (uint16_t)spinner_tail[d + 1] * frac) >> 8);
        if (d == n - 1) {               /* the LED the head moves into */
            uint8_t ahead = (uint8_t)(((uint16_t)255 * frac) >> 8);
            if (ahead > level)
                level = ahead;
        }
        set_led(grb, look, level);
        grb += 3;
        d = d ? d - 1 : n - 1;
    }
}

void fx_render(const look_t *look, uint32_t t_ms, uint8_t *grb, uint8_t n)
{
    uint16_t period = fx_period_ms(look->effect, look->speed);
    uint16_t phase;
    uint8_t px[3], level, k;

    if (period == 0)                    /* static effect: phase 0 */
        period = 1;
    phase = (uint16_t)(t_ms % period);

    switch (look->effect) {
    case FX_OFF:
        level = 0;
        break;
    case FX_BLINK:                      /* 50 % duty, starts on */
        level = phase < period / 2 ? 255 : 0;
        break;
    case FX_BREATHE: {                  /* squared triangle, starts dim */
        uint16_t x = (uint16_t)((uint32_t)phase * 512u / period);  /* 0..511 */
        uint8_t tri = x < 256 ? (uint8_t)x : (uint8_t)(511 - x);
        level = (uint8_t)(BREATHE_MIN_LEVEL +
                          (uint32_t)(255 - BREATHE_MIN_LEVEL) * tri * tri / (255u * 255u));
        break;
    }
    case FX_SPINNER:
        render_spinner(look, phase, period, grb, n);
        return;
    default:                            /* FX_SOLID and unknown effects */
        level = 255;
        break;
    }
    set_led(px, look, level);
    for (k = 0; k < n; k++) {
        *grb++ = px[0];
        *grb++ = px[1];
        *grb++ = px[2];
    }
}

uint8_t fx_mono_level(const look_t *look, uint32_t t_ms)
{
    if (look->bri == 0 || (look->r | look->g | look->b) == 0)
        return 0;                       /* the ring is dark too */

    switch (look->effect) {
    case FX_OFF:
        return 0;
    case FX_SPINNER: {                  /* heartbeat, starts dark */
        uint16_t x = (uint16_t)(t_ms % MONO_HEARTBEAT_MS * 510ul / MONO_HEARTBEAT_MS);
        uint8_t tri = x < 256 ? (uint8_t)x : (uint8_t)(510 - x);
        /* smoothstep: no sudden turn at the top and the bottom; squared, so
         * the brightness seems to change evenly */
        uint8_t s = (uint8_t)((uint32_t)tri * tri * (765u - 2u * tri) / 65025u);

        return (uint8_t)((uint32_t)s * s * MONO_HEARTBEAT_PEAK / 65025u);
    }
    case FX_BREATHE:                    /* starts on */
        return t_ms % (2ul * MONO_ATTENTION_MS) < MONO_ATTENTION_MS ? 255 : 0;
    case FX_BLINK: {                    /* flash, gap, flash, pause */
        uint32_t p = t_ms % (2ul * MONO_FLASH_MS + MONO_FLASH_GAP_MS + MONO_PAUSE_MS);

        if (p >= (uint32_t)MONO_FLASH_MS + MONO_FLASH_GAP_MS)
            p -= (uint32_t)MONO_FLASH_MS + MONO_FLASH_GAP_MS;
        return p < MONO_FLASH_MS ? 255 : 0;
    }
    default:                            /* FX_SOLID and unknown effects */
        return look->bri;
    }
}
