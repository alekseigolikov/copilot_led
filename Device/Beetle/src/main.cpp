/* main.cpp - Copilot Status LED firmware for the Beetle (CJMCU or DFRobot,
 * ATmega32U4 at 16 MHz, Arduino Leonardo compatible).
 *
 * For the host it is the same device as the Digispark firmware: a
 * vendor-defined USB HID device with the same IDs, strings and 8-byte
 * feature reports, driving a WS2812B ring. The USB part uses the hardware
 * USB of the ATmega32U4 through the Arduino core (PluggableUSB, no CDC
 * serial port); effects, report format and WS2812B output are shared with
 * the Digispark in ../Common. See README.md.
 *
 * License: GNU GPL v3, see LICENSE in the repository root.
 */
#include <Arduino.h>
#include <PluggableUSB.h>
#include <avr/pgmspace.h>
#include <avr/wdt.h>
#include <string.h>

#include "effects.h"
#include "ws2812.h"

/* ------------------------------ Build options ----------------------------- */

#ifndef NUM_LEDS
#define NUM_LEDS 12             /* LEDs on the ring */
#endif
#ifndef LED_PIN
#define LED_PIN 10              /* data pin: D10 (PB6) */
#endif
#ifndef MAX_BRIGHTNESS
#define MAX_BRIGHTNESS 140      /* brightness cap: 12 LEDs stay within 500 mA */
#endif
#ifndef STATUS_LED_PIN
#define STATUS_LED_PIN LED_BUILTIN  /* D13, the "L" LED if the board has it */
#endif
#ifndef STATUS_LED
#if STATUS_LED_PIN == LED_PIN
#define STATUS_LED 0            /* the ring uses that pin */
#else
#define STATUS_LED 1            /* the status LED shows the state too */
#endif
#endif

#ifdef CDC_ENABLED
#error "build with -DCDC_DISABLED: the board must be only the HID device"
#endif
#if NUM_LEDS < 1 || NUM_LEDS > 60
#error "NUM_LEDS must be 1..60"
#endif
#if LED_PIN < 8 || LED_PIN > 11
#error "LED_PIN must be 8..11 (D8..D11 = PB4..PB7, ws2812.c drives PORTB)"
#endif
#if MAX_BRIGHTNESS < 1 || MAX_BRIGHTNESS > 255
#error "MAX_BRIGHTNESS must be 1..255"
#endif
#if NUM_LEDS * MAX_BRIGHTNESS > 12 * 140
#warning "NUM_LEDS * MAX_BRIGHTNESS is above 12 * 140: white may draw more than 500 mA from USB"
#endif
#if STATUS_LED && STATUS_LED_PIN == LED_PIN
#error "STATUS_LED_PIN must differ from LED_PIN, or build with -DSTATUS_LED=0"
#endif
#if STATUS_LED && !digitalPinHasPWM(STATUS_LED_PIN)
#warning "STATUS_LED_PIN has no PWM: it lights only at levels from 128, the working heartbeat stays dark"
#endif

#define LED_BIT (LED_PIN - 4)   /* D8..D11 are PB4..PB7 */

/* --------------------------------- Timing --------------------------------- */

#define FRAME_MS                20      /* animation frame interval (50 fps) */
#define FRAME_STATIC_MS         1000    /* refresh of off/solid */
#define LATCH_US                300     /* data line low between frames: the LEDs latch */
#define STATUS_LED_MS           10      /* update interval of the status LED */

/* Power-on self-test: one dim white spinner revolution (~1 s). */
#define SELFTEST_BRIGHTNESS     32
#define SELFTEST_SPEED          167

/* ---------------------------------- State --------------------------------- */

/* Set in the USB interrupt; the main code copies them with interrupts off. */
static look_t usbLook;                  /* last look set by the host, starts off */
static volatile uint8_t usbLookPending; /* usbLook has changed */

static look_t hostLook;         /* main code's copy of usbLook */
static look_t shown;            /* look being rendered */
static uint32_t lookStart;      /* animation phase origin of shown (millis) */
static uint8_t lookChanged;     /* shown changed: send a frame now */
static uint8_t selfTest;        /* self-test running */
static uint8_t leds[3 * NUM_LEDS];  /* GRB */

/* ---------------------------------- USB ----------------------------------- */

enum {
    HID_GET_REPORT = 0x01,
    HID_GET_IDLE = 0x02,
    HID_GET_PROTOCOL = 0x03,
    HID_SET_REPORT = 0x09,
    HID_SET_IDLE = 0x0a,
    HID_SET_PROTOCOL = 0x0b,
    HID_DESCRIPTOR = 0x21,
    HID_REPORT_DESCRIPTOR = 0x22
};

/* Same report descriptor as the Digispark firmware. */
static const uint8_t reportDescriptor[] PROGMEM = {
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
    0x81, 0x02,         /*   INPUT (Data,Var,Abs): never sent */
    0xc0                /* END_COLLECTION */
};

#define HID_DESCRIPTOR_BYTES \
    9, HID_DESCRIPTOR, 0x01, 0x01, /* bcdHID 1.01 */ \
    0, 1, HID_REPORT_DESCRIPTOR, sizeof(reportDescriptor), 0

static const uint8_t hidDescriptor[9] PROGMEM = { HID_DESCRIPTOR_BYTES };

/* SET_REPORT data stage, in the USB interrupt. Like the Digispark, accepts
 * any length: missing bytes are 0, bytes after the 8th are ignored. */
static void receiveReport(uint16_t len)
{
    uint8_t packet[64], report[FX_REPORT_SIZE];
    uint8_t n, first = 1;
    look_t look;

    memset(report, 0, sizeof(report));
    while (len) {
        n = len > sizeof(packet) ? sizeof(packet) : (uint8_t)len;
        USB_RecvControl(packet, n);     /* one control OUT packet */
        if (first)
            memcpy(report, packet, n < sizeof(report) ? n : sizeof(report));
        first = 0;
        len -= n;
    }
    if (fx_look_from_report(&look, report, MAX_BRIGHTNESS)) {
        usbLook = look;
        usbLookPending = 1;
    }
}

class StatusLedHid : public PluggableUSBModule {
public:
    StatusLedHid() : PluggableUSBModule(1, 1, epType)
    {
        epType[0] = EP_TYPE_INTERRUPT_IN;
        PluggableUSB().plug(this);
    }

protected:
    int getInterface(uint8_t *interfaceCount) override
    {
        struct {
            InterfaceDescriptor interface;
            uint8_t hid[sizeof(hidDescriptor)];
            EndpointDescriptor in;
        } descriptors = {
            D_INTERFACE(pluggedInterface, 1, USB_DEVICE_CLASS_HUMAN_INTERFACE, 0, 0),
            { HID_DESCRIPTOR_BYTES },
            D_ENDPOINT(USB_ENDPOINT_IN(pluggedEndpoint), USB_ENDPOINT_TYPE_INTERRUPT,
                       FX_REPORT_SIZE, 10)
        };

        *interfaceCount += 1;
        return USB_SendControl(0, &descriptors, sizeof(descriptors));
    }

    int getDescriptor(USBSetup &setup) override
    {
        if (setup.bmRequestType != REQUEST_DEVICETOHOST_STANDARD_INTERFACE ||
            setup.wIndex != pluggedInterface)
            return 0;
        if (setup.wValueH == HID_REPORT_DESCRIPTOR)
            return USB_SendControl(TRANSFER_PGM, reportDescriptor, sizeof(reportDescriptor));
        if (setup.wValueH == HID_DESCRIPTOR)
            return USB_SendControl(TRANSFER_PGM, hidDescriptor, sizeof(hidDescriptor));
        return 0;
    }

    bool setup(USBSetup &setup) override
    {
        if (setup.wIndex != pluggedInterface)
            return false;

        if (setup.bmRequestType == REQUEST_DEVICETOHOST_CLASS_INTERFACE) {
            switch (setup.bRequest) {
            case HID_GET_REPORT: {      /* the status, for any report type */
                uint8_t report[FX_REPORT_SIZE];

                fx_status_report(report, &usbLook, NUM_LEDS);
                USB_SendControl(0, report, sizeof(report));
                return true;
            }
            case HID_GET_IDLE:
                USB_SendControl(0, &idleRate, 1);
                return true;
            case HID_GET_PROTOCOL:
                USB_SendControl(0, &protocol, 1);
                return true;
            }
        } else if (setup.bmRequestType == REQUEST_HOSTTODEVICE_CLASS_INTERFACE) {
            switch (setup.bRequest) {
            case HID_SET_REPORT:
                receiveReport(setup.wLength);
                return true;
            case HID_SET_IDLE:
                idleRate = setup.wValueH;
                return true;
            case HID_SET_PROTOCOL:
                protocol = setup.wValueL;
                return true;
            }
        }
        return false;
    }

    /* The USB serial number string. */
    uint8_t getShortName(char *name) override
    {
        memcpy(name, "CSL", 3);
        return 3;
    }

private:
    uint8_t epType[1];
    uint8_t idleRate = 0;
    uint8_t protocol = 1;       /* report protocol */
};

static StatusLedHid statusLedHid;

/* ---------------------------------- Main ---------------------------------- */

static void show(const look_t *look, uint32_t now)
{
    /* A resend of the same look must not make the animation jump. */
    if (look->effect != shown.effect || look->speed != shown.speed)
        lookStart = now;
    shown = *look;
    lookChanged = 1;
}

static void sendFrame(uint32_t now)
{
    static uint32_t lastSendUs;

    fx_render(&shown, now - lookStart, leds, NUM_LEDS);
    /* A new look can come right after a frame: sent sooner, it would only extend that frame. */
    while (micros() - lastSendUs < LATCH_US)
        ;
    ws2812_send(leds, sizeof(leds), LED_BIT);
    lastSendUs = micros();
}

void setup()
{
    static const look_t selfTestLook = {
        FX_SPINNER, 255, 255, 255, SELFTEST_BRIGHTNESS, SELFTEST_SPEED
    };

    /* USB_RecvControl() waits for the host without a timeout. */
    wdt_enable(WDTO_1S);

    ws2812_init(LED_BIT);
    delayMicroseconds(300);
    sendFrame(millis());            /* LEDs off (shown starts as "off") */
#if STATUS_LED
    analogWrite(STATUS_LED_PIN, 0);
#endif

    selfTest = 1;
    show(&selfTestLook, millis());
}

void loop()
{
#if STATUS_LED
    static uint32_t lastStatus;
    static int16_t statusLevel = -1;
#endif
    static uint32_t lastFrame;
    uint32_t now = millis();

    wdt_reset();

    if (usbLookPending) {
        noInterrupts();
        hostLook = usbLook;
        usbLookPending = 0;
        interrupts();
        selfTest = 0;
        show(&hostLook, now);
    } else if (selfTest && now - lookStart >= fx_period_ms(shown.effect, shown.speed)) {
        selfTest = 0;
        show(&hostLook, now);
    }

#if STATUS_LED
    if (lookChanged || now - lastStatus >= STATUS_LED_MS) {
        uint8_t level = fx_mono_level(&shown, now - lookStart);

        lastStatus = now;
        if (level != statusLevel) {
            statusLevel = level;
            analogWrite(STATUS_LED_PIN, level);
        }
    }
#endif

    if (lookChanged ||
        now - lastFrame >= (fx_is_animated(shown.effect) ? FRAME_MS : FRAME_STATIC_MS)) {
        lookChanged = 0;
        lastFrame = now;
        sendFrame(now);
    }
}
