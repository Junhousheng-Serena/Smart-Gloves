#ifndef ADS131M08_H
#define ADS131M08_H

#include "main.h"
#include <stdbool.h>

typedef struct {
    int32_t ain1;
    int32_t ain2;
    int32_t ain3;
    int32_t ain6;
    int32_t ain7;
} ADS131M08_Sample;

/* Call after MX_GPIO_Init and MX_SPI4_Init, with the ADC clock running. */
HAL_StatusTypeDef ADS131M08_Init(bool external_reference);
/* HAL_BUSY means DRDY is high. Call frequently from the acquisition loop. */
HAL_StatusTypeDef ADS131M08_TryRead(ADS131M08_Sample *sample);
HAL_StatusTypeDef ADS131M08_ReadStatus(uint16_t *status_word);

/* Gain is unity after initialization. Pass the actual reference in volts. */
float ADS131M08_ToVolts(int32_t counts, float reference_volts);

#endif
