// encoders.h - wheel encoders on the PCNT (pulse counter) hardware, full quadrature
#pragma once
#include <stdint.h>

void encoders_init(void);
void encoders_read(int32_t *left, int32_t *right);   // counts since boot, + = that wheel rolled forward
