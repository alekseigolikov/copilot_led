/* effects.h - LED effects and the HID report format of the Copilot Status LED.
 *
 * Pure C (no AVR headers), so it can be unit-tested on the host (host_test/).
 * LED buffers are GRB, 3 bytes per LED, as sent to WS2812B LEDs.
 */
#ifndef EFFECTS_H
#define EFFECTS_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define FX_PROTOCOL_VERSION 1
#define FX_FIRMWARE_MAJOR   0
#define FX_FIRMWARE_MINOR   1

#define FX_REPORT_SIZE      8       /* feature and input reports, no report ID */
#define FX_CMD_SET_LOOK     0x01

enum {
    FX_OFF = 0,
    FX_SOLID = 1,
    FX_BLINK = 2,
    FX_BREATHE = 3,
    FX_SPINNER = 4
};

typedef struct {
    uint8_t effect;     /* FX_*, already normalized */
    uint8_t r, g, b;    /* colour before brightness */
    uint8_t bri;        /* brightness, already clamped */
    uint8_t speed;      /* 0..255, 128 = default, higher = faster (WLED-like) */
} look_t;

/* Unknown effects are shown as solid. */
uint8_t fx_normalize_effect(uint8_t effect);

/* 1 for effects that change over time (blink, breathe, spinner). */
uint8_t fx_is_animated(uint8_t effect);

/* Blink/breathe period or spinner revolution in ms (0 for static effects). */
uint16_t fx_period_ms(uint8_t effect, uint8_t speed);

/* Parses a SET_REPORT payload (FX_REPORT_SIZE bytes). Returns 1 and fills
 * *look for a "set look" command, 0 for unknown commands. */
uint8_t fx_look_from_report(look_t *look, const uint8_t *report, uint8_t max_bri);

/* Builds the status report: 'C','S', protocol, firmware major, minor,
 * LED count, effect, brightness. */
void fx_status_report(uint8_t *report, const look_t *look, uint8_t num_leds);

/* Renders the look at t_ms milliseconds after it was set into grb[3 * n].
 * Any t_ms is valid; the animations simply repeat. */
void fx_render(const look_t *look, uint32_t t_ms, uint8_t *grb, uint8_t n);

/* Level 0..255 (PWM duty) of a single one-colour status LED, such as the
 * onboard LED, for the look at t_ms milliseconds after it was set. It can't
 * show colours, so every effect has its own pattern:
 *   spinner (working):   slow breathing up to ~half brightness (heartbeat)
 *   breathe (attention): 1 s on, 1 s off at full brightness
 *   blink (error):       two short flashes at full brightness, 2 s pause
 *   solid (done, idle):  steady at the look's brightness
 *   off, black colour:   off
 * The timings are the MONO_* defines at the top of effects.c; override them
 * with -D build flags. */
uint8_t fx_mono_level(const look_t *look, uint32_t t_ms);

#ifdef __cplusplus
}
#endif

#endif
