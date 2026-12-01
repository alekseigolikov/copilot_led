/* main.c - Copilot Status LED firmware for the Digispark (ATtiny85, 16.5 MHz).
 *
 * A vendor-defined USB HID device (V-USB, low speed) that drives a WS2812B
 * ring. The host sends a "look" (effect, colour, brightness, speed) as an
 * 8-byte feature report; the effects are rendered here. See README.md for
 * the protocol.
 *
 * License: GNU GPL v3, see LICENSE in the repository root (V-USB itself is
 * GPL v2 or v3, see lib/usbdrv/License.txt).
 */
#include <avr/interrupt.h>
#include <avr/io.h>
#include <avr/pgmspace.h>
#include <avr/wdt.h>
#include <string.h>
#include <util/delay.h>

#include "usbdrv.h"
#include "effects.h"
#include "ws2812.h"

/* ------------------------------ Build options ----------------------------- */

#ifndef NUM_LEDS
#define NUM_LEDS 12             /* LEDs on the ring */
#endif
#ifndef LED_PIN
#define LED_PIN 2               /* data pin: PB2 = P2 */
#endif
#ifndef MAX_BRIGHTNESS
#define MAX_BRIGHTNESS 140      /* brightness cap: 12 LEDs stay within 500 mA */
#endif
#ifndef STATUS_LED_PIN
#define STATUS_LED_PIN 1        /* onboard LED: P1 (model A), P0 on model B */
#endif
#ifndef STATUS_LED
#if STATUS_LED_PIN == LED_PIN
#define STATUS_LED 0            /* the ring uses that pin */
#else
#define STATUS_LED 1            /* the onboard LED shows the state too */
#endif
#endif

#if NUM_LEDS < 1 || NUM_LEDS > 60
#error "NUM_LEDS must be 1..60"
#endif
#if LED_PIN < 0 || LED_PIN > 2
#error "LED_PIN must be 0, 1 or 2 (P3 and P4 are USB, P5 is reset)"
#endif
#if MAX_BRIGHTNESS < 1 || MAX_BRIGHTNESS > 255
#error "MAX_BRIGHTNESS must be 1..255"
#endif
#if NUM_LEDS * MAX_BRIGHTNESS > 12 * 140
#warning "NUM_LEDS * MAX_BRIGHTNESS is above 12 * 140: white may draw more than 500 mA from USB"
#endif
#if STATUS_LED && STATUS_LED_PIN != 0 && STATUS_LED_PIN != 1
#error "STATUS_LED_PIN must be 0 or 1 (the Timer0 PWM pins)"
#endif
#if STATUS_LED && STATUS_LED_PIN == LED_PIN
#error "STATUS_LED_PIN must differ from LED_PIN, or build with -DSTATUS_LED=0"
#endif

/* --------------------------------- Timing --------------------------------- */

/* ms after a SETUP/OUT packet and after a bus reset without LED frames: the
 * frames disable interrupts, so V-USB would miss packets meanwhile. */
#define QUIET_AFTER_PACKET_MS   30
#define QUIET_AFTER_RESET_MS    2000
#define POLL_TIMEOUT_MS         100     /* no interrupt-IN poll seen: free-run */
#define FRAME_SYNCED_MS         12      /* min. frame interval, synced to polls */
#define FRAME_FREE_MS           20      /* frame interval, not synced (50 fps) */
#define FRAME_STATIC_MS         1000    /* refresh of off/solid */
#define STATUS_LED_MS           10      /* update interval of the status LED */

/* Power-on self-test: one dim white spinner revolution (~1 s). */
#define SELFTEST_BRIGHTNESS     32
#define SELFTEST_SPEED          167

/* ---------------------------------- State --------------------------------- */

enum { SELFTEST_PENDING, SELFTEST_RUNNING, SELFTEST_DONE };

static uint32_t now;            /* ms (Timer1 ticks of 0.993 ms) since start */
static uint32_t quietUntil;     /* no LED frames before this time... */
static uint8_t quietActive;     /* ...while set: a stale quietUntil would wrap after 24.8 days */
static look_t hostLook;         /* last look set by the host, starts off */
static look_t shown;            /* look being rendered */
static uint32_t lookStart;      /* animation phase origin of shown */
static uint8_t lookChanged;     /* shown changed: send a frame soon */
static uint8_t cmdSeen;         /* the host has sent a look since power-on */
static uint8_t selfTest = SELFTEST_PENDING;
static uint8_t busReset;        /* set by usbHadReset() */
uint8_t usbRxActivity;          /* set by USB_RX_USER_HOOK (usbconfig.h) */

static uint8_t leds[3 * NUM_LEDS];  /* GRB */
static uint8_t reply[FX_REPORT_SIZE];
static uint8_t cmd[FX_REPORT_SIZE];
static uint8_t cmdLen, cmdRemaining;
static uint8_t idleRate;

/* --------------------------------- Helpers -------------------------------- */

static void quietFor(uint16_t ms)
{
    uint32_t until = now + ms;

    if (!quietActive || (int32_t)(until - quietUntil) > 0) {
        quietUntil = until;
        quietActive = 1;
    }
}

static uint8_t isQuiet(void)
{
    if (quietActive && (int32_t)(now - quietUntil) >= 0)
        quietActive = 0;
    return quietActive;
}

static void show(const look_t *look)
{
    /* A resend of the same look must not make the animation jump. */
    if (look->effect != shown.effect || look->speed != shown.speed)
        lookStart = now;
    shown = *look;
    lookChanged = 1;
}

static void setHostLook(const look_t *look)
{
    hostLook = *look;
    cmdSeen = 1;
    selfTest = SELFTEST_DONE;
    show(&hostLook);
}

/* ---------------------------------- USB ----------------------------------- */

PROGMEM const char usbHidReportDescriptor[] = {
    0x06, 0x00, 0xff,   /* USAGE_PAGE (Vendor Defined 0xFF00) */
    0x09, 0x01,         /* USAGE (Vendor Usage 1) */
    0xa1, 0x01,         /* COLLECTION (Application) */
    0x15, 0x00,         /*   LOGICAL_MINIMUM (0) */
    0x26, 0xff, 0x00,   /*   LOGICAL_MAXIMUM (255) */
    0x75, 0x08,         /*   REPORT_SIZE (8) */
    0x95, 0x08,         /*   REPORT_COUNT (8) */
    0x09, 0x01,         /*   USAGE (Vendor Usage 1) */
    0xb2, 0x02, 0x01,   /*   FEATURE (Data,Var,Abs,Buf): look / status */
    0x09, 0x02,         /*   USAGE (Vendor Usage 2) */
    0x81, 0x02,         /*   INPUT (Data,Var,Abs): status */
    0xc0                /* END_COLLECTION */
};
_Static_assert(sizeof(usbHidReportDescriptor) == USB_CFG_HID_REPORT_DESCRIPTOR_LENGTH,
               "update USB_CFG_HID_REPORT_DESCRIPTOR_LENGTH in usbconfig.h");
_Static_assert(sizeof((char[]){USB_CFG_VENDOR_NAME}) == USB_CFG_VENDOR_NAME_LEN,
               "update USB_CFG_VENDOR_NAME_LEN in usbconfig.h");
_Static_assert(sizeof((char[]){USB_CFG_DEVICE_NAME}) == USB_CFG_DEVICE_NAME_LEN,
               "update USB_CFG_DEVICE_NAME_LEN in usbconfig.h");

usbMsgLen_t usbFunctionSetup(uchar data[8])
{
    usbRequest_t *rq = (void *)data;

    if ((rq->bmRequestType & USBRQ_TYPE_MASK) != USBRQ_TYPE_CLASS)
        return 0;
    switch (rq->bRequest) {
    case USBRQ_HID_GET_REPORT:      /* the status, for any report type */
        fx_status_report(reply, &hostLook, NUM_LEDS);
        usbMsgPtr = (usbMsgPtr_t)reply;
        return sizeof(reply);
    case USBRQ_HID_SET_REPORT:
        if (rq->wLength.word == 0)
            return 0;
        memset(cmd, 0, sizeof(cmd));
        cmdLen = 0;
        cmdRemaining = rq->wLength.word > 255 ? 255 : rq->wLength.bytes[0];
        return USB_NO_MSG;          /* data comes via usbFunctionWrite() */
    case USBRQ_HID_GET_IDLE:
        usbMsgPtr = (usbMsgPtr_t)&idleRate;
        return 1;
    case USBRQ_HID_SET_IDLE:
        idleRate = rq->wValue.bytes[1];
        return 0;
    }
    return 0;
}

/* SET_REPORT data. Like usbFunctionSetup(), called from usbPoll(). */
uchar usbFunctionWrite(uchar *data, uchar len)
{
    look_t look;

    if (cmdRemaining == 0)
        return 1;
    if (len > cmdRemaining)
        len = cmdRemaining;
    cmdRemaining -= len;
    for (; len; len--, data++)
        if (cmdLen < sizeof(cmd))
            cmd[cmdLen++] = *data;
    if (cmdRemaining)
        return 0;
    if (fx_look_from_report(&look, cmd, MAX_BRIGHTNESS))
        setHostLook(&look);
    return 1;
}

/* ------------------------- Oscillator calibration ------------------------- */

/* usbMeasureFrameLength() result for an exact F_CPU: 1499 * F_CPU / 10.5 MHz */
#define OSC_TARGET  ((1499UL * (F_CPU / 1000) + 5250) / 10500)

/* 1 if the bus shows SE0 (keep-alive or EOP) within ~30 ms. Without it
 * usbMeasureFrameLength() would wait for seconds. Interrupts are off. */
static uint8_t busActive(void)
{
    uint16_t i = 0;

    do {
        if (!(USBIN & USBMASK))
            return 1;
    } while (--i);
    return 0;
}

/* Micronucleus already tuned OSCCAL to 16.5 MHz; keep it tuned (temperature,
 * supply) after each bus reset. Walks OSCCAL in single steps towards the
 * target and keeps the best value: no big jumps that could take the PLL out
 * of its range, and it stops at the 127/128 range boundary because the
 * frequency jumps there. Keeps the old value if the measurements look wrong.
 * Each measurement takes ~1 ms, usually 2-4 are needed. */
static void calibrateOscillator(void)
{
    uint8_t orig = OSCCAL, best = orig, i;
    uint16_t bestDev = 0xffff;
    int8_t dir = 0;

    if (!busActive())
        return;
    for (i = 0; i < 32; i++) {
        uint16_t x, dev;
        int8_t step;

        wdt_reset();
        x = usbMeasureFrameLength();
        dev = x > OSC_TARGET ? x - OSC_TARGET : OSC_TARGET - x;
        if (x == 0 || dev > OSC_TARGET / 8)
            break;                          /* timeout or not a keep-alive */
        if (dev < bestDev) {
            bestDev = dev;
            best = OSCCAL;
        }
        step = x < OSC_TARGET ? 1 : -1;     /* too slow: increase OSCCAL */
        if (step != dir && dir != 0)
            break;                          /* passed the target */
        dir = step;
        if (OSCCAL == (step > 0 ? 255 : 0))
            break;
        OSCCAL += step;
    }
    OSCCAL = bestDev <= OSC_TARGET / 32 ? best : orig;
}

/* USB_RESET_HOOK (usbconfig.h): the bus reset has ended. Runs in usbPoll(). */
void usbHadReset(void)
{
    cli();
    calibrateOscillator();
    sei();
    busReset = 1;
}

/* ---------------------------------- Main ---------------------------------- */

#if STATUS_LED
/* Status LED on OC0A (PB0) or OC0B (PB1): Timer0 phase-correct PWM at
 * 16.5 MHz / 8 / 510 = 4 kHz, where 0 is steady off and 255 steady on. The
 * timer drives the pin, so ws2812_send() writing PORTB doesn't disturb it. */
static void statusLedInit(void)
{
    DDRB |= 1 << STATUS_LED_PIN;
#if STATUS_LED_PIN == 0
    TCCR0A = (1 << COM0A1) | (1 << WGM00);
#else
    TCCR0A = (1 << COM0B1) | (1 << WGM00);
#endif
    TCCR0B = 1 << CS01;
}

static void statusLedSet(uint8_t level)
{
#if STATUS_LED_PIN == 0
    OCR0A = level;
#else
    OCR0B = level;
#endif
}
#endif

static void sendFrame(void)
{
    fx_render(&shown, now - lookStart, leds, NUM_LEDS);
    ws2812_send(leds, sizeof(leds), LED_PIN);
}

int main(void)
{
    static const look_t selfTestLook = {
        FX_SPINNER, 255, 255, 255, SELFTEST_BRIGHTNESS, SELFTEST_SPEED
    };
    uint8_t report[FX_REPORT_SIZE];
    uint8_t tcnt, armed = 0, polled;
    uint32_t lastPoll = (uint32_t)0 - 1000, lastFrame = 0;
#if STATUS_LED
    uint32_t lastStatus = 0;
#endif
    uint16_t i;

    MCUSR = 0;
    wdt_enable(WDTO_1S);
    TCCR1 = (1 << CS13) | (1 << CS12) | (1 << CS11) | (1 << CS10); /* CK/16384 */

    ws2812_init(LED_PIN);
#if STATUS_LED
    statusLedInit();
#endif
    _delay_us(300);
    sendFrame();                    /* LEDs off (shown starts as "off") */

    usbInit();
    usbDeviceDisconnect();          /* re-enumerate: the bootloader was connected */
    for (i = 0; i < 250; i++) {
        wdt_reset();
        _delay_ms(1);
    }
    usbDeviceConnect();
    sei();

    quietFor(QUIET_AFTER_RESET_MS);     /* self-test also without a USB host */
    tcnt = TCNT1;
    for (;;) {
        uint8_t t;

        wdt_reset();
        usbPoll();
        t = TCNT1;
        now += (uint8_t)(t - tcnt);
        tcnt = t;

        if (busReset) {
            busReset = 0;
            quietFor(QUIET_AFTER_RESET_MS);
            if (!cmdSeen)
                selfTest = SELFTEST_PENDING;
        }
        if (usbRxActivity) {
            usbRxActivity = 0;
            quietFor(QUIET_AFTER_PACKET_MS);
        }

        /* An empty interrupt-IN buffer means the host has just polled it:
         * the next poll is >= 8 ms away, a safe time for an LED frame. */
        polled = 0;
        if (usbInterruptIsReady()) {
            if (armed) {
                polled = 1;
                lastPoll = now;
            }
            fx_status_report(report, &hostLook, NUM_LEDS);
            usbSetInterrupt(report, sizeof(report));
            armed = 1;
        }

#if STATUS_LED
        /* No interrupts are disabled here, so also while the ring is quiet. */
        if (now - lastStatus >= STATUS_LED_MS) {
            lastStatus = now;
            statusLedSet(fx_mono_level(&shown, now - lookStart));
        }
#endif

        if (isQuiet())
            continue;

        if (selfTest == SELFTEST_PENDING) {
            selfTest = SELFTEST_RUNNING;
            show(&selfTestLook);
            lookStart = now;            /* also when restarted by a bus reset */
        } else if (selfTest == SELFTEST_RUNNING &&
                   now - lookStart >= fx_period_ms(shown.effect, shown.speed)) {
            selfTest = SELFTEST_DONE;
            show(&hostLook);
        }

        if (now - lastPoll < POLL_TIMEOUT_MS) {
            if (!polled)
                continue;
            i = FRAME_SYNCED_MS;
        } else {
            i = FRAME_FREE_MS;
        }
        if (!fx_is_animated(shown.effect))
            i = FRAME_STATIC_MS;
        if (lookChanged || now - lastFrame >= i) {
            lookChanged = 0;
            lastFrame = now;
            sendFrame();
        }
    }
}
