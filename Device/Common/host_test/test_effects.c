/* Host test of src/effects.c: run ./run.sh (any C compiler, no AVR needed). */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../src/effects.h"

static int checks, failures;

#define CHECK(cond) do { \
        checks++; \
        if (!(cond)) { \
            failures++; \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #cond); \
        } \
    } while (0)

/* Renders into a heap buffer of exactly 3 * n bytes, so the address
 * sanitizer catches writes past the end. Free the result. */
static uint8_t *render(const look_t *look, uint32_t t, uint8_t n)
{
    uint8_t *grb = malloc(3u * n);

    if (!grb) {
        perror("malloc");
        exit(2);
    }
    memset(grb, 0xa5, 3u * n);
    fx_render(look, t, grb, n);
    return grb;
}

static int all_black(const uint8_t *grb, uint8_t n)
{
    for (unsigned i = 0; i < 3u * n; i++)
        if (grb[i])
            return 0;
    return 1;
}

static int uniform(const uint8_t *grb, uint8_t n)
{
    for (unsigned k = 1; k < n; k++)
        if (memcmp(grb, grb + 3 * k, 3) != 0)
            return 0;
    return 1;
}

static unsigned led_sum(const uint8_t *grb, uint8_t k)
{
    return (unsigned)grb[3 * k] + grb[3 * k + 1] + grb[3 * k + 2];
}

/* Index of the brightest LED (the spinner head). */
static uint8_t brightest(const uint8_t *grb, uint8_t n)
{
    uint8_t best = 0;

    for (uint8_t k = 1; k < n; k++)
        if (led_sum(grb, k) > led_sum(grb, best))
            best = k;
    return best;
}

static look_t make_look(uint8_t effect, uint8_t r, uint8_t g, uint8_t b, uint8_t bri, uint8_t speed)
{
    look_t look = {effect, r, g, b, bri, speed};
    return look;
}

/* TESTS */

static void test_off(void)
{
    look_t look = make_look(FX_OFF, 255, 255, 255, 140, 128);
    uint32_t times[] = {0, 1234, 0xffffffffu};

    for (unsigned i = 0; i < sizeof(times) / sizeof(times[0]); i++) {
        uint8_t *grb = render(&look, times[i], 12);
        CHECK(all_black(grb, 12));
        free(grb);
    }
}

static void test_solid(void)
{
    look_t look = make_look(FX_SOLID, 255, 128, 0, 255, 128);
    uint8_t *grb;

    grb = render(&look, 0, 12);             /* full brightness: exact colour, GRB order */
    CHECK(grb[0] == 128 && grb[1] == 255 && grb[2] == 0);
    CHECK(uniform(grb, 12));
    free(grb);
    grb = render(&look, 5000, 12);          /* static */
    CHECK(grb[0] == 128 && grb[1] == 255 && grb[2] == 0);
    free(grb);

    look.bri = 128;                         /* about half */
    grb = render(&look, 0, 12);
    CHECK(grb[0] == 64 && grb[1] == 128 && grb[2] == 0);
    CHECK(uniform(grb, 12));
    free(grb);

    look = make_look(FX_SOLID, 1, 1, 1, 1, 128);    /* very dim stays visible */
    grb = render(&look, 0, 12);
    CHECK(grb[0] == 1 && grb[1] == 1 && grb[2] == 1);
    free(grb);

    look.bri = 0;
    grb = render(&look, 0, 12);
    CHECK(all_black(grb, 12));
    free(grb);
}

static void test_report(void)
{
    const uint8_t set[8] = {FX_CMD_SET_LOOK, FX_SOLID, 10, 20, 30, 255, 77, 0};
    const uint8_t expected_status[8] = {'C', 'S', 1, 0, 1, 12, FX_SOLID, 140};
    uint8_t rep[8], status[8];
    look_t look;

    CHECK(fx_look_from_report(&look, set, 140) == 1);
    CHECK(look.effect == FX_SOLID && look.r == 10 && look.g == 20 && look.b == 30);
    CHECK(look.bri == 140);                 /* clamped to MAX_BRIGHTNESS */
    CHECK(look.speed == 77);
    fx_status_report(status, &look, 12);
    CHECK(memcmp(status, expected_status, 8) == 0);

    memcpy(rep, set, 8);
    rep[5] = 100;                           /* below the cap: unchanged */
    CHECK(fx_look_from_report(&look, rep, 140) == 1 && look.bri == 100);

    for (unsigned e = 0; e <= 255; e++) {   /* unknown effects -> solid */
        rep[1] = (uint8_t)e;
        CHECK(fx_look_from_report(&look, rep, 140) == 1);
        CHECK(look.effect == (e <= FX_SPINNER ? (uint8_t)e : FX_SOLID));
    }

    memset(&look, 0x5a, sizeof(look));     /* unknown commands are ignored */
    rep[0] = 0x00;
    CHECK(fx_look_from_report(&look, rep, 140) == 0);
    rep[0] = 0x02;
    CHECK(fx_look_from_report(&look, rep, 140) == 0);
    CHECK(look.effect == 0x5a && look.bri == 0x5a);
}

static void test_blink(void)
{
    look_t look = make_look(FX_BLINK, 255, 0, 0, 255, 128);
    uint16_t p = fx_period_ms(FX_BLINK, 128);
    uint8_t *grb;

    CHECK(p == 2000 - 128 * 6);
    grb = render(&look, 0, 12);             /* starts on */
    CHECK(grb[1] == 255 && uniform(grb, 12));
    free(grb);
    grb = render(&look, p / 2 - 1, 12);
    CHECK(grb[1] == 255);
    free(grb);
    grb = render(&look, p / 2, 12);         /* 50 % duty */
    CHECK(all_black(grb, 12));
    free(grb);
    grb = render(&look, p - 1, 12);
    CHECK(all_black(grb, 12));
    free(grb);
    grb = render(&look, p, 12);             /* next period */
    CHECK(grb[1] == 255);
    free(grb);
}

/* TESTS 2 */

static void test_breathe(void)
{
    look_t look = make_look(FX_BREATHE, 255, 255, 255, 255, 128);
    uint16_t p = fx_period_ms(FX_BREATHE, 128);
    uint8_t *grb, prev = 0;

    CHECK(p == 4000 - 128 * 12);
    grb = render(&look, 0, 12);             /* starts dim: ~8 % */
    CHECK(grb[0] == 20 && uniform(grb, 12));
    free(grb);
    grb = render(&look, p / 2, 12);         /* full at half period */
    CHECK(grb[0] == 255 && grb[1] == 255 && grb[2] == 255);
    free(grb);
    grb = render(&look, p, 12);
    CHECK(grb[0] == 20);
    free(grb);

    /* Smooth even at the highest speed: rises, then falls, small steps. */
    look.speed = 255;
    p = fx_period_ms(FX_BREATHE, 255);
    for (uint32_t t = 0; t <= p; t++) {
        uint8_t level;

        grb = render(&look, t, 1);
        level = grb[0];
        free(grb);
        CHECK(level >= 20);
        if (t > 0) {
            CHECK(t <= p / 2 ? level >= prev : level <= prev);
            CHECK(abs((int)level - (int)prev) <= 3);
        }
        prev = level;
    }
}

static void test_spinner(void)
{
    look_t look = make_look(FX_SPINNER, 255, 255, 255, 255, 128);
    uint16_t p = fx_period_ms(FX_SPINNER, 128);
    uint8_t *grb, *again, visited[12] = {0};

    CHECK(p == 2000 - 128 * 6);
    grb = render(&look, 0, 12);             /* head on LED 0, tail behind it */
    CHECK(brightest(grb, 12) == 0);
    CHECK(grb[0] == 255);
    CHECK(led_sum(grb, 11) > led_sum(grb, 10) && led_sum(grb, 10) > led_sum(grb, 9));
    CHECK(led_sum(grb, 9) > 0 && led_sum(grb, 8) == 0 && led_sum(grb, 1) == 0);
    free(grb);

    /* The head moves one LED per p / 12 ms and visits every LED. */
    for (uint8_t k = 0; k < 12; k++) {
        uint32_t t = (uint32_t)(2 * k + 1) * p / 24;
        unsigned lit = 0;

        grb = render(&look, t, 12);
        CHECK(brightest(grb, 12) == k);
        visited[brightest(grb, 12)] = 1;
        for (uint8_t i = 0; i < 12; i++)
            lit += led_sum(grb, i) > 0;
        CHECK(lit >= 3 && lit <= 5);        /* head + tail (+ next LED fading in) */
        again = render(&look, t + 7u * p, 12);  /* repeats every revolution */
        CHECK(memcmp(grb, again, 36) == 0);
        free(again);
        free(grb);
    }
    for (uint8_t k = 0; k < 12; k++)
        CHECK(visited[k]);
}

/* TESTS 3 */

static void test_periods(void)
{
    uint16_t prev_blink = 0xffff, prev_breathe = 0xffff;

    CHECK(fx_period_ms(FX_BLINK, 0) == 2000 && fx_period_ms(FX_BREATHE, 0) == 4000);
    CHECK(fx_period_ms(FX_SPINNER, 255) == 470 && fx_period_ms(FX_BREATHE, 255) == 940);
    CHECK(fx_period_ms(FX_OFF, 128) == 0 && fx_period_ms(FX_SOLID, 128) == 0);
    for (unsigned s = 0; s <= 255; s++) {   /* within limits, faster with speed */
        uint16_t blink = fx_period_ms(FX_BLINK, (uint8_t)s);
        uint16_t breathe = fx_period_ms(FX_BREATHE, (uint8_t)s);

        CHECK(blink >= 200 && blink <= 2000 && blink <= prev_blink);
        CHECK(breathe >= 500 && breathe <= 4000 && breathe <= prev_breathe);
        CHECK(fx_period_ms(FX_SPINNER, (uint8_t)s) == blink);
        prev_blink = blink;
        prev_breathe = breathe;
    }
    CHECK(fx_is_animated(FX_BLINK) && fx_is_animated(FX_BREATHE) && fx_is_animated(FX_SPINNER));
    CHECK(!fx_is_animated(FX_OFF) && !fx_is_animated(FX_SOLID));
}

/* Every effect, speed, brightness and time extreme on 1, 12 and 60 LEDs:
 * no out-of-bounds access or overflow (sanitizers), channels never above
 * the colour, brightness 0 always black. */
static void test_extremes(void)
{
    const uint8_t speeds[] = {0, 1, 127, 128, 254, 255};
    const uint8_t bris[] = {0, 1, 140, 255};
    const uint32_t times[] = {0, 1, 999, 0x7fffffffu, 0x80000000u, 0xfffffffeu, 0xffffffffu};
    const uint8_t sizes[] = {1, 12, 60};

    for (uint8_t e = 0; e <= 6; e++)
        for (unsigned s = 0; s < sizeof(speeds); s++)
            for (unsigned b = 0; b < sizeof(bris); b++)
                for (unsigned t = 0; t < sizeof(times) / sizeof(times[0]); t++)
                    for (unsigned z = 0; z < sizeof(sizes); z++) {
                        look_t look = make_look(e, 200, 100, 7, bris[b], speeds[s]);
                        uint8_t n = sizes[z], *grb = render(&look, times[t], n);
                        int ok = 1;

                        for (uint8_t k = 0; k < n; k++)
                            ok &= grb[3 * k] <= 100 && grb[3 * k + 1] <= 200 && grb[3 * k + 2] <= 7;
                        CHECK(ok);
                        if (bris[b] == 0)
                            CHECK(all_black(grb, n));
                        free(grb);
                    }
}

/* now - start with unsigned 32-bit ms counters keeps working across the
 * counter wrap (every ~49.7 days). */
static void test_timer_wrap(void)
{
    look_t look = make_look(FX_SPINNER, 0, 0, 255, 255, 200);
    uint32_t start = 0xffffff00u, now = 0x00000100u;
    uint8_t *a = render(&look, now - start, 12), *b = render(&look, 512, 12);

    CHECK(now - start == 512);
    CHECK(memcmp(a, b, 36) == 0);
    free(a);
    free(b);
}

static void test_sizes(void)
{
    look_t look = make_look(FX_SPINNER, 0, 255, 0, 255, 128);
    uint16_t p = fx_period_ms(FX_SPINNER, 128);
    uint8_t visited[60] = {0};

    for (uint32_t t = 0; t < p; t += 5) {   /* single LED: always lit (green) */
        uint8_t *grb = render(&look, t, 1);
        CHECK(grb[0] >= 120 && grb[1] == 0 && grb[2] == 0);
        free(grb);
    }
    for (uint8_t k = 0; k < 60; k++) {      /* 60 LEDs: head visits all */
        uint8_t *grb = render(&look, (uint32_t)(2 * k + 1) * p / 120, 60);
        CHECK(brightest(grb, 60) == k);
        visited[brightest(grb, 60)] = 1;
        free(grb);
    }
    for (uint8_t k = 0; k < 60; k++)
        CHECK(visited[k]);
}

/* Single status LED: one pattern per effect, see effects.h. */
static void test_mono(void)
{
    static const struct { uint16_t t; uint8_t level; } error_pattern[] = {
        {0, 255}, {99, 255}, {100, 0}, {299, 0}, {300, 255}, {399, 255},
        {400, 0}, {2399, 0}, {2400, 255}, {2700, 255}, {2800, 0}
    };
    const uint32_t times[] = {0, 1, 999, 0x7fffffffu, 0x80000000u, 0xfffffffeu, 0xffffffffu};
    look_t look;
    unsigned lit = 0;
    uint8_t prev = 0, peak = 0;

    for (uint8_t e = 0; e <= 6; e++)        /* black or brightness 0: dark */
        for (uint32_t t = 0; t < 6000; t += 7) {
            look = make_look(e, 0, 0, 0, 255, 128);
            CHECK(fx_mono_level(&look, t) == 0);
            look = make_look(e, 255, 255, 255, 0, 128);
            CHECK(fx_mono_level(&look, t) == 0);
        }
    look = make_look(FX_OFF, 255, 255, 255, 255, 128);
    CHECK(fx_mono_level(&look, 0) == 0 && fx_mono_level(&look, 1234) == 0);

    /* solid (done, dim idle): steady at the look's brightness */
    look = make_look(FX_SOLID, 0, 255, 40, 120, 128);
    CHECK(fx_mono_level(&look, 0) == 120 && fx_mono_level(&look, 98765) == 120);
    look = make_look(FX_SOLID, 20, 20, 40, 10, 128);
    CHECK(fx_mono_level(&look, 0) == 10);

    /* attention: 1 s on, 1 s off at full brightness, whatever speed and
     * brightness the ring uses */
    look = make_look(FX_BREATHE, 255, 100, 0, 1, 0);
    CHECK(fx_mono_level(&look, 0) == 255 && fx_mono_level(&look, 999) == 255);
    CHECK(fx_mono_level(&look, 1000) == 0 && fx_mono_level(&look, 1999) == 0);
    CHECK(fx_mono_level(&look, 2000) == 255);
    look.speed = 255;
    look.bri = 140;
    CHECK(fx_mono_level(&look, 1500) == 0 && fx_mono_level(&look, 2500) == 255);

    /* error: two 100 ms flashes 200 ms apart, then 2 s dark */
    look = make_look(FX_BLINK, 255, 0, 0, 120, 200);
    for (unsigned i = 0; i < sizeof(error_pattern) / sizeof(error_pattern[0]); i++)
        CHECK(fx_mono_level(&look, error_pattern[i].t) == error_pattern[i].level);
    for (uint32_t t = 0; t < 2400; t++)
        lit += fx_mono_level(&look, t) != 0;
    CHECK(lit == 200);

    /* working: a 5 s breath from dark up to 64 (~half as bright) and back,
     * without jumps */
    look = make_look(FX_SPINNER, 0, 80, 255, 120, 160);
    for (uint32_t t = 0; t <= 5000; t += 10) {
        uint8_t level = fx_mono_level(&look, t);

        CHECK(level <= 64);
        CHECK(level == fx_mono_level(&look, t + 5000));
        CHECK(abs(level - prev) <= 2);
        CHECK(t <= 2500 ? level >= prev : level <= prev);
        if (level > peak)
            peak = level;
        prev = level;
    }
    CHECK(fx_mono_level(&look, 0) == 0 && fx_mono_level(&look, 2500) == 64 && peak == 64);

    for (uint8_t e = 0; e <= 6; e++)        /* time extremes */
        for (unsigned i = 0; i < sizeof(times) / sizeof(times[0]); i++) {
            uint8_t level;

            look = make_look(e, 1, 2, 3, 140, 255);
            level = fx_mono_level(&look, times[i]);
            if (e == FX_OFF)
                CHECK(level == 0);
            else if (e == FX_SPINNER)
                CHECK(level <= 64);
            else if (e == FX_SOLID || e > FX_SPINNER)
                CHECK(level == 140);
            else
                CHECK(level == 0 || level == 255);
        }
}

int main(void)
{
    test_off();
    test_solid();
    test_report();
    test_blink();
    test_breathe();
    test_spinner();
    test_periods();
    test_extremes();
    test_timer_wrap();
    test_sizes();
    test_mono();
    printf("%d checks, %d failed\n", checks, failures);
    return failures ? 1 : 0;
}
