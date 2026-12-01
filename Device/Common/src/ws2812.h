/* ws2812.h - WS2812B output on PORTB (ATtiny85, ATmega32U4). */
#ifndef WS2812_H
#define WS2812_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Makes the data pin (PB<pin>) a low output. Wait >= 300 us before the
 * first ws2812_send() so the LEDs see a reset. */
void ws2812_init(uint8_t pin);

/* Sends len bytes (GRB order, 3 per LED) to PB<pin>. Interrupts are
 * disabled meanwhile: ~1.3 us per bit, ~0.4 ms for 12 LEDs. The LEDs latch
 * the data after the line stays low for >= 300 us, so the caller must not
 * send the next frame earlier. */
void ws2812_send(const uint8_t *data, uint16_t len, uint8_t pin);

#ifdef __cplusplus
}
#endif

#endif
