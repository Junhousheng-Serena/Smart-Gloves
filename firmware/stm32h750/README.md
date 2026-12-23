# STM32H750 采集固件

`magnetic` 工程运行在 STM32H750VBT6 上。主循环分别轮询 ADS131M08、MMC5983MA 和手掌上的一颗 BMI160，将最近一次读数、时间戳和有效位合成 S1 帧。香橙派端的 [rk3588_receiver.py](rk3588_receiver.py) 校验串口数据，每帧输出一行 JSON。它可以独立于沟通板运行。

## 编译

1. 在 Keil µVision 5 中打开 [MDK-ARM/magnetic.uvprojx](MDK-ARM/magnetic.uvprojx)，选择 `magnetic` 目标和 Arm Compiler 5.06。工程使用 STM32H7xx_DFP 设备包和 25 MHz 外部主时钟，系统时钟配置为 480 MHz。
2. 对照[模拟前端图纸](../../hardware/analog-front-end/)检查实物接线以及 [main.c](Core/Src/main.c) 中的 `ADS_EXTERNAL_REFERENCE`。随工程提供的默认值为 `false`，使用 ADC 内部参考。
3. 执行 **Rebuild all target files**。成功后生成 `MDK-ARM/magnetic/magnetic.hex` 和 `magnetic.axf`。下载前确认目标芯片、供电和 SWD 接线。

工程已包含启动文件、所需的 STM32CubeH7 V1.12.1 HAL 和 CMSIS 文件，可直接构建。[magnetic.ioc](magnetic.ioc) 用于查看 CubeMX 配置。重新生成代码后请检查 SPI3 引脚复用、片选初始电平、UART5 初始化和三个传感器源文件是否仍在工程中。部分板级设置写在自动生成区域外的手工代码中。

## 接口

| 器件 | 总线与引脚 | 固件行为 |
| --- | --- | --- |
| [ADS131M08](Core/Src/ads131m08.c) | SPI4 模式 1，PE12/PE13/PE14 为 SCK/MISO/MOSI，PE11 为 CS，PE10 为 DRDY | 主循环轮询 DRDY 低电平，读取 AIN1、2、3、6、7 |
| [MMC5983MA](Core/Src/mmc5983ma.c) | SPI3 模式 3，PB3/PB4 为 AF6，PB5 为 AF7，PC12 为 CS | 触发单次测量，等就绪后读取三轴 18 位计数 |
| [BMI160](Core/Src/bmi160.c) | SPI1 模式 3，PA5/PA6/PA7 为 SCK/MISO/MOSI，PA4 为 CS0 | 只采集手掌 IMU，±4 g、±500 °/s，100 Hz |
| RS485 | UART5 TX 为 PB6，RX 为 PB12，DE 为 PD11 | 1 000 000 波特，8N1，单向发送。PC8 配置了硬件 DE，板上实际使用 PD11 |
| 调试串口 | USART1 TX 为 PA9，RX 为 PA10 | 115200 波特，8N1，输出启动、磁场和状态信息 |

## 串口联调

扩展板 RS485 的 A、B 和信号地接到 USB 转 RS485 适配器对应端子。香橙派使用自动方向或只接收的适配器。调试口使用独立的 3.3 V USB 转 TTL 适配器，接 PA9 到 RX 并共地。

在香橙派的本目录运行以下命令。第一行在当前 Python 环境安装串口依赖，第二行读取 100 个通过校验的 S1 帧。按实际设备名替换 `/dev/ttyUSB0`，去掉 `--limit 100` 可连续接收。

```sh
python3 -m pip install pyserial
python3 rk3588_receiver.py --port /dev/ttyUSB0 --limit 100
```

接收程序把 JSON 写到标准输出，诊断信息写到标准错误。先看 `valid_mask`，再看对应传感器的 `valid` 和 `age_ms`。单独调试五指时只需最低位为 1。磁场或 IMU 未接入时仍可读应变数据。

| 现象 | 检查方法 |
| --- | --- |
| 只有 `MAG,...` 和 `STATUS,...` 文本 | 当前接入 USART1 调试口。S1 帧从 UART5 经过 RS485 发送 |
| `strain.counts` 为 `null` | 在 USART1 查 `INIT,sensor=0,HAL=0`，再检查 DRDY、片选、晶振和 SPI4 接线 |
| 弯曲手指时其他通道变化最大 | 对照[五指接线表](../../hardware/analog-front-end/README.md#接线与通道)，逐指检查 H2、H3、H4、H5、H1 |
| 接收端报告坏帧或序号跳变 | 核对波特率、A/B 线序和参考地，同时查看调试口的 `TX_ERR`。此计数只反映本机发送失败 |

## S1 帧

帧为 ASCII 文本，以实际 CR LF 结束。字段顺序由 [send_snapshot()](Core/Src/main.c) 决定。

```text
$S1,seq,frame_ms,valid,adc_ms,mag_ms,imu_ms,a1,a2,a3,a6,a7,mx,my,mz,ax,ay,az,gx,gy,gz*CCCC\r\n
```

| 字段 | 解释 |
| --- | --- |
| `seq`、`frame_ms` | 32 位发送尝试序号和组帧毫秒计数。复位时归零，计数溢出时回绕 |
| `valid` | 十进制位掩码。bit 0 表示应变，bit 1 表示磁场，bit 2 表示 IMU。例如 5 表示应变和 IMU 有效 |
| `adc_ms`、`mag_ms`、`imu_ms` | 三组读数各自的采样时间戳。按 32 位无符号减法计算样本年龄 |
| `a1,a2,a3,a6,a7` | 五路 ADC 计数在发送前取反，范围为 −8 388 607 至 +8 388 608。接收端保留这一极性 |
| `mx,my,mz` | 三轴磁场原始计数。接收端输出 `magnetic.uT`，单位为微特斯拉 |
| `ax,ay,az,gx,gy,gz` | 手掌加速度和角速度原始计数。接收端按 8192 LSB/g 和 65.6 LSB/(°/s) 换算为 mg 和 °/s |
| `CCCC` | CRC-16/CCITT-FALSE，初值 0xFFFF，多项式 0x1021，无反射，结果不异或。覆盖从 `S1` 到 `gz` 末位的所有字节，排除 `$`、`*` 和帧尾 |

固件每隔约 20 ms 尝试发送一次快照，目标为 50 帧/秒。各传感器独立采样，只保留最新读数。只有初始化成功、已读到样本且年龄不超过 100 ms 的组才置有效位。无效字段可能保留旧值，接收程序将对应数组置为 `null`。读取失败或连续 1 秒无新样本时，固件每隔约 2 秒单独重试该设备。串口阻塞和初始化重试都可能延长组帧间隔。

## 离线验证

在本目录运行以下命令，验证 CRC、分包与重同步、时间戳回绕、量程及固件帧格式。测试只需 Python 标准库。

```sh
python3 -B -m unittest -v test_rk3588_receiver
```

在有 GCC 的主机上，第一行把实际 ADC 驱动与模拟 HAL 编译为测试程序，第二行检查参考源选择、寄存器回读、DRDY、五路有符号数解码及超时后的片选释放。模拟头文件仅用于主机测试。

```sh
gcc -std=c99 -Wall -Wextra -Werror -Itests/mock -ICore/Inc tests/test_ads131m08.c Core/Src/ads131m08.c -o test_ads131m08
./test_ads131m08
```

上述检查不测量实物噪声、持续帧率或端到端延迟。板上仍需观察逐指弯曲、静止漂移和接收端的 `sequence_gap`。
