#include "ads131m08.h"
#include "spi.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

GPIO_TypeDef port_e;
SPI_HandleTypeDef hspi4;
static GPIO_PinState cs = GPIO_PIN_SET, drdy = GPIO_PIN_SET;
static unsigned transfers;
static HAL_StatusTypeDef spi_status = HAL_OK;
static uint16_t clock_reg, reply;
static int bad_readback;
static uint8_t frame[30];

void HAL_Delay(uint32_t ms) { (void)ms; }

void HAL_GPIO_WritePin(GPIO_TypeDef *port, uint16_t pin, GPIO_PinState state)
{
    assert(port == GPIOE && pin == GPIO_PIN_11);
    cs = state;
}

GPIO_PinState HAL_GPIO_ReadPin(GPIO_TypeDef *port, uint16_t pin)
{
    assert(port == GPIOE && pin == GPIO_PIN_10);
    return drdy;
}

HAL_StatusTypeDef HAL_SPI_TransmitReceive(SPI_HandleTypeDef *spi, uint8_t *tx,
                                          uint8_t *rx, uint16_t size, uint32_t timeout)
{
    assert(spi == &hspi4 && cs == GPIO_PIN_RESET);
    assert(size == sizeof(frame) && timeout > 0);
    ++transfers;
    if (spi_status != HAL_OK) return spi_status;

    /* Register reads and reset are acknowledged in the next frame. */
    memcpy(rx, frame, sizeof(frame));
    rx[0] = (uint8_t)(reply >> 8);
    rx[1] = (uint8_t)reply;
    reply = 0;
    switch ((tx[0] << 8) | tx[1]) {
    case 0x0011: reply = 0xFF28; break;
    case 0xA000: reply = 0x2800; break;
    case 0x6180: clock_reg = (uint16_t)((tx[3] << 8) | tx[4]); break;
    case 0xA180: reply = clock_reg ^ bad_readback; break;
    case 0: break;
    default: assert(0 && "unexpected command");
    }
    return HAL_OK;
}

int main(void)
{
    ADS131M08_Sample sample = {0};
    assert(ADS131M08_Init(false) == HAL_OK && clock_reg == 0xCE0E);
    assert(ADS131M08_Init(true) == HAL_OK && clock_reg == 0xCE4E);
    bad_readback = 1;
    assert(ADS131M08_Init(false) == HAL_ERROR && cs == GPIO_PIN_SET);

    unsigned before = transfers;
    assert(ADS131M08_TryRead(NULL) == HAL_ERROR);
    assert(ADS131M08_TryRead(&sample) == HAL_BUSY && transfers == before);

    /* Nonzero unused channels catch a shifted word or wrong channel order. */
    const uint32_t words[] = {11, 0x7FFFFF, 0x800000, 0xFFFFFF, 44, 55, 0, 0x010203};
    for (unsigned i = 0; i < 8; ++i) {
        frame[3 * i + 3] = (uint8_t)(words[i] >> 16);
        frame[3 * i + 4] = (uint8_t)(words[i] >> 8);
        frame[3 * i + 5] = (uint8_t)words[i];
    }
    drdy = GPIO_PIN_RESET;
    assert(ADS131M08_TryRead(&sample) == HAL_OK && cs == GPIO_PIN_SET);
    assert(sample.ain1 == 8388607 && sample.ain2 == -8388608 && sample.ain3 == -1);
    assert(sample.ain6 == 0 && sample.ain7 == 0x010203);
    assert(ADS131M08_ToVolts(sample.ain2, 1.25f) == -1.25f);
    spi_status = HAL_TIMEOUT;
    assert(ADS131M08_TryRead(&sample) == HAL_TIMEOUT && cs == GPIO_PIN_SET);
    assert(sample.ain7 == 0x010203);
    puts("ADS131M08 host checks passed");
    return 0;
}
