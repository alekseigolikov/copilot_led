/* ws2812.c - WS2812B output of the Copilot Status LED (PORTB of the
 * ATtiny85 or the ATmega32U4; the timing adapts to F_CPU).
 *
 * Adapted from light_ws2812, https://github.com/cpldcpu/light_ws2812
 * (light_ws2812_AVR/Light_WS2812/light_ws2812.c). Original header:
 *
 * light weight WS2812 lib V2.5b
 *
 * Controls WS2811/WS2812/WS2812B RGB-LEDs
 * Author: Tim (cpldcpu@gmail.com)
 *
 * Jan 18, 2014  v2.0b Initial Version
 * Nov 29, 2015  v2.3  Added SK6812RGBW support
 * Nov 11, 2023  v2.5  Added support for ports that cannot be addressed with "out"
 *                       Added LGT8F88A support
 * May 1, 2024   v2.6 Added support for reduced core AVRs
 *
 * License: GNU GPL v2+ (see License.txt)
 *
 * Changes for this project: only the inner loop that writes the port with a
 * single-cycle "out" (light_ws2812 uses it for reduced-core AVRs; PORTB of
 * the ATtiny85 and of the ATmega32U4 is in the I/O space, so it fits here
 * too), "rjmp .+0" as the 2-cycle nop, interrupts always disabled while
 * sending, no reset delay (the caller keeps frames far enough apart), the
 * shifted byte is declared as an in/out asm operand. Used here under the
 * GPL v3, see LICENSE in the repository root.
 */
#include "ws2812.h"

#include <avr/io.h>

/* Timing in ns */
#define w_zeropulse   350
#define w_onepulse    900
#define w_totalperiod 1250

/* Fixed cycles used by the inner loop */
#define w_fixedlow    2
#define w_fixedhigh   4
#define w_fixedtotal  8

#define w_zerocycles    (((F_CPU/1000)*w_zeropulse          )/1000000)
#define w_onecycles     (((F_CPU/1000)*w_onepulse    +500000)/1000000)
#define w_totalcycles   (((F_CPU/1000)*w_totalperiod +500000)/1000000)

/* w1 - nops between rising edge and falling edge - low */
#define w1 (w_zerocycles-w_fixedlow)
/* w2   nops between fe low and fe high */
#define w2 (w_onecycles-w_fixedhigh-w1)
/* w3   nops to complete loop */
#define w3 (w_totalcycles-w_fixedtotal-w1-w2)

#if w1>0
  #define w1_nops w1
#else
  #define w1_nops  0
#endif

/* The only critical timing parameter is the minimum pulse length of the "0".
 * Warn or throw error if this timing can not be met with current F_CPU settings. */
#define w_lowtime ((w1_nops+w_fixedlow)*1000000)/(F_CPU/1000)
#if w_lowtime>550
   #error "Light_ws2812: Sorry, the clock speed is too low. Did you set F_CPU correctly?"
#elif w_lowtime>450
   #warning "Light_ws2812: The timing is critical and may only work on WS2812B, not on WS2812(S)."
   #warning "Please consider a higher clockspeed, if possible"
#endif

#if w2>0
#define w2_nops w2
#else
#define w2_nops  0
#endif

#if w3>0
#define w3_nops w3
#else
#define w3_nops  0
#endif

#define w_nop1  "nop      \n\t"
#define w_nop2  "rjmp .+0 \n\t"
#define w_nop4  w_nop2 w_nop2
#define w_nop8  w_nop4 w_nop4
#define w_nop16 w_nop8 w_nop8

/* FUNCTIONS */

void ws2812_init(uint8_t pin)
{
    PORTB &= (uint8_t)~(1 << pin);
    DDRB |= (uint8_t)(1 << pin);
}

void ws2812_send(const uint8_t *data, uint16_t len, uint8_t pin)
{
    uint8_t curbyte, ctr, maskhi, masklo;
    uint8_t sreg_prev = SREG;

    __asm__ volatile ("cli" ::: "memory");
    /* masklo and maskhi are written to PORTB to drive the data line low or
     * high, keeping the other PORTB bits (USB lines included) unchanged. */
    masklo = PORTB & (uint8_t)~(1 << pin);
    maskhi = masklo | (uint8_t)(1 << pin);

    while (len--) {
        curbyte = *data++;

        __asm__ volatile(
        "       ldi   %0,8  \n\t"
        "1:                 \n\t"
        "       out   %2,%3 \n\t"    /*  '1' [01] '0' [01] - re */
#if (w1_nops&1)
w_nop1
#endif
#if (w1_nops&2)
w_nop2
#endif
#if (w1_nops&4)
w_nop4
#endif
#if (w1_nops&8)
w_nop8
#endif
#if (w1_nops&16)
w_nop16
#endif
        "       sbrs  %1,7  \n\t"    /*  '1' [03] '0' [02] */
        "       out   %2,%4 \n\t"    /*  '1' [--] '0' [03] - fe-low */
        "       lsl   %1    \n\t"    /*  '1' [04] '0' [04] */
#if (w2_nops&1)
  w_nop1
#endif
#if (w2_nops&2)
  w_nop2
#endif
#if (w2_nops&4)
  w_nop4
#endif
#if (w2_nops&8)
  w_nop8
#endif
#if (w2_nops&16)
  w_nop16
#endif
        "       out   %2,%4 \n\t"    /*  '1' [+1] '0' [+1] - fe-high */
#if (w3_nops&1)
w_nop1
#endif
#if (w3_nops&2)
w_nop2
#endif
#if (w3_nops&4)
w_nop4
#endif
#if (w3_nops&8)
w_nop8
#endif
#if (w3_nops&16)
w_nop16
#endif
        "       dec   %0    \n\t"    /*  '1' [+2] '0' [+2] */
        "       brne  1b    \n\t"    /*  '1' [+4] '0' [+4] */
        :   "=&d" (ctr), "+r" (curbyte)
        :   "I" (_SFR_IO_ADDR(PORTB)), "r" (maskhi), "r" (masklo)
        );
    }

    SREG = sreg_prev;
}