#ifndef BMI160_H
#define BMI160_H

#include "main.h"

typedef struct {
    int16_t ax, ay, az;
    int16_t gx, gy, gz;
    uint32_t timestamp_ms; /* Host tick at burst read, not BMI160 sensor time. */
} BMI160_Sample;

typedef struct {
    uint8_t chip_id, pmu_status, error_reg;
    uint8_t acc_conf, acc_range, gyr_conf, gyr_range;
} BMI160_Diagnostics;

typedef enum {
    BMI160_CS0 = 0, /* PA4 */
    BMI160_CS4,     /* PA1 */
    BMI160_CS5,     /* PB2 */
    BMI160_DEVICE_COUNT
} BMI160_Device;

/* SPI1 mode 3, PA5/PA6/PA7, software CS PA4/PA1/PB2.
 * 100 Hz normal bandwidth, +/-4 g (8192 LSB/g), +/-500 dps (65.6 LSB/dps).
 * Call after MX_GPIO_Init() and MX_SPI1_Init(), in thread/main context. */
HAL_StatusTypeDef BMI160_Init(BMI160_Device device);
/* HAL_BUSY: accelerometer or gyroscope have no fresh sample. Never publishes stale data. */
HAL_StatusTypeDef BMI160_TryRead(BMI160_Device device, BMI160_Sample *sample);
HAL_StatusTypeDef BMI160_GetDiagnostics(BMI160_Device device, BMI160_Diagnostics *diag);

#endif
