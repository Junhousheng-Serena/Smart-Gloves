/* USER CODE BEGIN Header */
/**
  ******************************************************************************
  * @file           : main.c
  * @brief          : Main program body
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2026 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */
/* USER CODE END Header */
/* Includes ------------------------------------------------------------------*/
#include "main.h"
#include "usart.h"
#include "spi.h"
#include "gpio.h"

/* Private includes ----------------------------------------------------------*/
/* USER CODE BEGIN Includes */
#include <stdio.h>
#include <string.h>
#include "bmi160.h"
#include "ads131m08.h"
#include "mmc5983ma.h"
/* USER CODE END Includes */

/* Private typedef -----------------------------------------------------------*/
/* USER CODE BEGIN PTD */

/* USER CODE END PTD */

/* Private define ------------------------------------------------------------*/
/* USER CODE BEGIN PD */

/* USER CODE END PD */

/* Private macro -------------------------------------------------------------*/
/* USER CODE BEGIN PM */

/* USER CODE END PM */

/* Private variables ---------------------------------------------------------*/

/* USER CODE BEGIN PV */

/* USER CODE END PV */

/* Private function prototypes -----------------------------------------------*/
void SystemClock_Config(void);
static void MPU_Config(void);
/* USER CODE BEGIN PFP */

/* USER CODE END PFP */

/* Private user code ---------------------------------------------------------*/
/* USER CODE BEGIN 0 */
/* Snapshot stream: 50 Hz, UART5 1000000 8N1; only palm IMU CS0. */
#define STREAM_PERIOD_MS 20U
#define MAG_DEBUG_PERIOD_MS 100U
#define FRESH_LIMIT_MS 100U
#define SENSOR_TIMEOUT_MS 1000U
#define RETRY_PERIOD_MS 2000U
#define ADS_EXTERNAL_REFERENCE false

static ADS131M08_Sample adc;
static MMC5983MA_Raw mag;
static BMI160_Sample imu;
/* Index 0=ADC, 1=magnetometer B_CS4/PC12, 2=palm BMI160 IMU_CS0/PA4. */
static HAL_StatusTypeDef sensor_status[3];
static uint32_t sample_ms[3], retry_ms[3], initialized_ms[3];
static uint8_t seen[3], mag_pending;
static uint32_t sequence, tx_errors;

static void debug_text(const char *text)
{
  (void)HAL_UART_Transmit(&huart1, (const uint8_t *)text,
                          (uint16_t)strlen(text), 100);
}

static bool sample_is_fresh(unsigned index, uint32_t now)
{
  return sensor_status[index] == HAL_OK && seen[index] &&
         now - sample_ms[index] <= FRESH_LIMIT_MS;
}

static void print_magnetic_sample(uint32_t now)
{
  if (!sample_is_fresh(1, now)) return;

  char line[32];
  (void)snprintf(line, sizeof(line), "MAG,%lu,%lu,%lu\r\n",
      (unsigned long)mag.x, (unsigned long)mag.y, (unsigned long)mag.z);
  debug_text(line);
}

static void initialize_sensor(unsigned index)
{
  char line[120];
  seen[index] = 0;
  if (index == 0) sensor_status[index] = ADS131M08_Init(ADS_EXTERNAL_REFERENCE);
  else if (index == 1)
  {
    MMC5983MA_InitInfo info;
    mag_pending = 0;
    sensor_status[index] = MMC5983MA_Init(&info);
    (void)snprintf(line, sizeof(line), "MAG_INIT,HAL=%d,ID=0x%02X,STAGE=%s\r\n",
        (int)sensor_status[index], (unsigned)info.product_id, info.stage);
    debug_text(line);
  }
  else sensor_status[index] = BMI160_Init(BMI160_CS0);
  retry_ms[index] = initialized_ms[index] = HAL_GetTick();
  (void)snprintf(line, sizeof(line), "INIT,sensor=%u,HAL=%d\r\n",
      index, (int)sensor_status[index]);
  debug_text(line);
}

static void poll_sensors(void)
{
  for (unsigned i = 0; i < 3; ++i)
  {
    uint32_t now = HAL_GetTick();
    if (sensor_status[i] != HAL_OK)
    {
      if (now - retry_ms[i] >= RETRY_PERIOD_MS) initialize_sensor(i);
      continue;
    }
    const bool mag_reading = i == 1 && mag_pending;
    HAL_StatusTypeDef status;
    if (i == 0) status = ADS131M08_TryRead(&adc);
    else if (i == 1)
    {
      if (!mag_pending)
      {
        status = MMC5983MA_StartMeasurement();
        if (status == HAL_OK)
        {
          mag_pending = 1;
          status = HAL_BUSY;
        }
      }
      else
      {
        status = MMC5983MA_TryRead(&mag);
        if (status != HAL_BUSY) mag_pending = 0;
      }
    }
    else status = BMI160_TryRead(BMI160_CS0, &imu);
    now = HAL_GetTick();
    if (status == HAL_OK)
    {
      sample_ms[i] = i == 2 ? imu.timestamp_ms : now;
      seen[i] = 1;
    }
    else if (status != HAL_BUSY ||
             now - (seen[i] ? sample_ms[i] : initialized_ms[i]) >= SENSOR_TIMEOUT_MS)
    {
      sensor_status[i] = HAL_ERROR;
      retry_ms[i] = now;
      seen[i] = 0;
      if (i == 1)
      {
        char line[56];
        (void)snprintf(line, sizeof(line), "MAG_FAIL,STEP=%s,HAL=%d\r\n",
            mag_reading ? "WAIT_READ" : "TRIGGER", (int)status);
        debug_text(line);
      }
    }
  }
}

/* CRC-16/CCITT-FALSE: poly=0x1021, init=0xFFFF, no reflection/xorout. */
static uint16_t stream_crc(const char *data, unsigned length)
{
  uint16_t crc = 0xFFFFU;
  for (unsigned i = 0; i < length; ++i)
  {
    crc ^= (uint16_t)(uint8_t)data[i] << 8;
    for (unsigned bit = 0; bit < 8; ++bit)
      crc = (uint16_t)((crc & 0x8000U) ? (crc << 1) ^ 0x1021U : crc << 1);
  }
  return crc;
}

static void send_snapshot(void)
{
  char frame[384];
  uint32_t now = HAL_GetTick();
  unsigned valid = 0;
  for (unsigned i = 0; i < 3; ++i)
    if (sample_is_fresh(i, now))
      valid |= 1U << i;
  /* ADC signs match the previous ADS serial output. No strain calibration. */
  int n = snprintf(frame, sizeof(frame),
      "$S1,%lu,%lu,%u,%lu,%lu,%lu,%ld,%ld,%ld,%ld,%ld,"
      "%lu,%lu,%lu,%d,%d,%d,%d,%d,%d",
      (unsigned long)sequence++, (unsigned long)now, valid,
      (unsigned long)sample_ms[0], (unsigned long)sample_ms[1], (unsigned long)sample_ms[2],
      -(long)adc.ain1, -(long)adc.ain2, -(long)adc.ain3, -(long)adc.ain6, -(long)adc.ain7,
      (unsigned long)mag.x, (unsigned long)mag.y, (unsigned long)mag.z,
      (int)imu.ax, (int)imu.ay, (int)imu.az, (int)imu.gx, (int)imu.gy, (int)imu.gz);
  if (n <= 0 || (unsigned)n + 8U > sizeof(frame)) { ++tx_errors; return; }
  uint16_t crc = stream_crc(frame + 1, (unsigned)n - 1U);
  int tail = snprintf(frame + n, sizeof(frame) - (unsigned)n, "*%04X\r\n", (unsigned)crc);
  if (tail != 7) { ++tx_errors; return; }
  HAL_GPIO_WritePin(DE_GPIO_Port, DE_Pin, GPIO_PIN_SET);
  HAL_Delay(1); /* Conservative transceiver enable setup time. */
  HAL_StatusTypeDef status = HAL_UART_Transmit(&huart5, (const uint8_t *)frame,
                                               (uint16_t)(n + tail), 20);
  /* HAL_OK includes UART TC (last stop bit), so DE can now be released. */
  if (status != HAL_OK)
  {
    ++tx_errors;
    (void)HAL_UART_AbortTransmit(&huart5);
  }
  HAL_GPIO_WritePin(DE_GPIO_Port, DE_Pin, GPIO_PIN_RESET);
}
/* USER CODE END 0 */

/**
  * @brief  The application entry point.
  * @retval int
  */
int main(void)
{

  /* USER CODE BEGIN 1 */

  /* USER CODE END 1 */

  /* MPU Configuration--------------------------------------------------------*/
  MPU_Config();

  /* MCU Configuration--------------------------------------------------------*/

  /* Reset of all peripherals, Initializes the Flash interface and the Systick. */
  HAL_Init();

  /* USER CODE BEGIN Init */

  /* USER CODE END Init */

  /* Configure the system clock */
  SystemClock_Config();

  /* USER CODE BEGIN SysInit */

  /* USER CODE END SysInit */

  /* Initialize all configured peripherals */
  MX_GPIO_Init();
  MX_SPI1_Init();
  MX_SPI3_Init();
  MX_SPI4_Init();
  MX_USART1_UART_Init();
  MX_UART5_Init();
  /* USER CODE BEGIN 2 */
  HAL_GPIO_WritePin(DE_GPIO_Port, DE_Pin, GPIO_PIN_RESET);
  debug_text("\r\nRS485 S1: UART5 1000000 8N1, 50Hz, ADS5 + MAG XYZ + BMI160 CS0\r\n");
  debug_text("USART1 115200 8N1: MAG,X_raw,Y_raw,Z_raw (18-bit)\r\n");
  debug_text("MMC5983MA: SPI3 PB3/PB4 AF6, PB5 AF7, CS PC12\r\n");
  for (unsigned i = 0; i < 3; ++i) initialize_sensor(i);
  uint32_t last_send = HAL_GetTick();
  uint32_t last_debug = last_send;
  uint32_t last_mag_debug = last_send;
/* USER CODE END 2 */

  /* Infinite loop */
  /* USER CODE BEGIN WHILE */
  while (1)
  {
    /* USER CODE END WHILE */

    /* USER CODE BEGIN 3 */
    poll_sensors();
    uint32_t now = HAL_GetTick();
    if (now - last_send >= STREAM_PERIOD_MS)
    {
      last_send = now;
      send_snapshot();
    }
    if (now - last_mag_debug >= MAG_DEBUG_PERIOD_MS)
    {
      last_mag_debug = now;
      print_magnetic_sample(now);
    }
    if (now - last_debug >= 1000U)
    {
      char line[160];
      (void)snprintf(line, sizeof(line),
          "STATUS,ADC=%d,MAG=%d,IMU_CS0=%d,SEQ=%lu,TX_ERR=%lu\r\n",
          (int)sensor_status[0], (int)sensor_status[1], (int)sensor_status[2],
          (unsigned long)sequence, (unsigned long)tx_errors);
      debug_text(line);
      last_debug = now;
    }
    HAL_Delay(1);
  }

/* USER CODE END 3 */
}

/**
  * @brief System Clock Configuration
  * @retval None
  */
void SystemClock_Config(void)
{
  RCC_OscInitTypeDef RCC_OscInitStruct = {0};
  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};

  /** Supply configuration update enable
  */
  HAL_PWREx_ConfigSupply(PWR_LDO_SUPPLY);

  /** Configure the main internal regulator output voltage
  */
  __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE0);

  while(!__HAL_PWR_GET_FLAG(PWR_FLAG_VOSRDY)) {}

  /** Initializes the RCC Oscillators according to the specified parameters
  * in the RCC_OscInitTypeDef structure.
  */
  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSE;
  RCC_OscInitStruct.HSEState = RCC_HSE_ON;
  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;
  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_HSE;
  RCC_OscInitStruct.PLL.PLLM = 5;
  RCC_OscInitStruct.PLL.PLLN = 192;
  RCC_OscInitStruct.PLL.PLLP = 2;
  RCC_OscInitStruct.PLL.PLLQ = 5;
  RCC_OscInitStruct.PLL.PLLR = 2;
  RCC_OscInitStruct.PLL.PLLRGE = RCC_PLL1VCIRANGE_2;
  RCC_OscInitStruct.PLL.PLLVCOSEL = RCC_PLL1VCOWIDE;
  RCC_OscInitStruct.PLL.PLLFRACN = 0;
  if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK)
  {
    Error_Handler();
  }

  /** Initializes the CPU, AHB and APB buses clocks
  */
  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK|RCC_CLOCKTYPE_SYSCLK
                              |RCC_CLOCKTYPE_PCLK1|RCC_CLOCKTYPE_PCLK2
                              |RCC_CLOCKTYPE_D3PCLK1|RCC_CLOCKTYPE_D1PCLK1;
  RCC_ClkInitStruct.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
  RCC_ClkInitStruct.SYSCLKDivider = RCC_SYSCLK_DIV1;
  RCC_ClkInitStruct.AHBCLKDivider = RCC_HCLK_DIV2;
  RCC_ClkInitStruct.APB3CLKDivider = RCC_APB3_DIV2;
  RCC_ClkInitStruct.APB1CLKDivider = RCC_APB1_DIV2;
  RCC_ClkInitStruct.APB2CLKDivider = RCC_APB2_DIV2;
  RCC_ClkInitStruct.APB4CLKDivider = RCC_APB4_DIV2;

  if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_4) != HAL_OK)
  {
    Error_Handler();
  }
}

/* USER CODE BEGIN 4 */

/* USER CODE END 4 */

 /* MPU Configuration */

void MPU_Config(void)
{
  MPU_Region_InitTypeDef MPU_InitStruct = {0};

  /* Disables the MPU */
  HAL_MPU_Disable();

  /** Initializes and configures the Region and the memory to be protected
  */
  MPU_InitStruct.Enable = MPU_REGION_ENABLE;
  MPU_InitStruct.Number = MPU_REGION_NUMBER0;
  MPU_InitStruct.BaseAddress = 0x0;
  MPU_InitStruct.Size = MPU_REGION_SIZE_4GB;
  MPU_InitStruct.SubRegionDisable = 0x87;
  MPU_InitStruct.TypeExtField = MPU_TEX_LEVEL0;
  MPU_InitStruct.AccessPermission = MPU_REGION_NO_ACCESS;
  MPU_InitStruct.DisableExec = MPU_INSTRUCTION_ACCESS_DISABLE;
  MPU_InitStruct.IsShareable = MPU_ACCESS_SHAREABLE;
  MPU_InitStruct.IsCacheable = MPU_ACCESS_NOT_CACHEABLE;
  MPU_InitStruct.IsBufferable = MPU_ACCESS_NOT_BUFFERABLE;

  HAL_MPU_ConfigRegion(&MPU_InitStruct);
  /* Enables the MPU */
  HAL_MPU_Enable(MPU_PRIVILEGED_DEFAULT);

}

/**
  * @brief  This function is executed in case of error occurrence.
  * @retval None
  */
void Error_Handler(void)
{
  /* USER CODE BEGIN Error_Handler_Debug */
  /* User can add his own implementation to report the HAL error return state */
  __disable_irq();
  while (1)
  {
  }
  /* USER CODE END Error_Handler_Debug */
}
#ifdef USE_FULL_ASSERT
/**
  * @brief  Reports the name of the source file and the source line number
  *         where the assert_param error has occurred.
  * @param  file: pointer to the source file name
  * @param  line: assert_param error line source number
  * @retval None
  */
void assert_failed(uint8_t *file, uint32_t line)
{
  /* USER CODE BEGIN 6 */
  /* User can add his own implementation to report the file name and line number,
     ex: printf("Wrong parameters value: file %s on line %d\r\n", file, line) */
  /* USER CODE END 6 */
}
#endif /* USE_FULL_ASSERT */
