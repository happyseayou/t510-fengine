# T510 TIME/SPEC UDP Payload（TIME v2/v3、SPEC v8）

本文是当前 T510 F-engine 的 TIME 与 SPEC UDP 线格式合同。RTL 发送端、Python
诊断代码、Rust 接收机和下游程序都应按本文解释 UDP payload；`sample0` 始终属于
RFDC 的 `320 MS/s` 复基带时基，不能按 `3.84 GS/s` 模拟采样时钟解释。

## 帧与报文长度

TIME 保持128-byte头；current SPEC v8使用256、384或640字节头。历史SPEC v2/v3、v4、v5分别使用128、160、192-byte头，保留离线解析：

| 层次 | 字节数 | 内容 |
| --- | ---: | --- |
| Ethernet II header | 14 | 无 VLAN tag |
| IPv4 header | 20 | IHL=5，protocol=UDP |
| UDP header | 8 | checksum 当前为0 |
| T510 header | TIME 128 / SPEC v8 256 / 384 / 640 | 16 / 32 / 48 / 80 个64-bit word |
| TIME 或 SPEC payload | 8192 | TIME 固定 IQ16，SPEC 可选 IQ16、IQ8、IQ4 |

TIME 与历史 SPEC v2/v3 满足：

- UDP payload（T510 header + 产品 payload）：`8320 B`
- UDP datagram（含 UDP header）：`8328 B`
- Ethernet frame（不含 FCS）：`8362 B`

默认 IQ16 的 SPEC v8 UDP payload为`8448 B`，UDP datagram为`8456 B`，Ethernet frame不含FCS为`8490 B`。接收机必须启用足以容纳该帧的 jumbo MTU。TIME 默认使用 UDP 端口
`4300..4307`，SPEC 默认使用 `4308..4323`；端口属于部署路由配置，不改变下面的
payload 布局。

## 128-byte 公共头（默认 IQ16）

头由16个64-bit word组成。每个 word 在线上按 little-endian 字节顺序发送；下表的
位段则按读成 little-endian `u64` 后的逻辑位号表示。也就是说，应先用
`u64::from_le_bytes`/`unpack("<Q")` 读取，再按位拆字段。

| Word | bits `63..0` | TIME | SPEC |
| ---: | --- | --- | --- |
| 0 | `{magic[31:0], version[15:0], header_bytes[15:0]}` | `magic=0x54353130`，`header_bytes=128` | 同 magic，版本 8，头长 128×(1+N) |
| 1 | `{board_id, stream_type, epoch_mode, flags}`，每项16 bit | `stream_type=1` | `stream_type=0` |
| 2 | `unix_sec[63:0]` | 公共时间元数据 | 同 TIME |
| 3 | `pps_count[63:0]` | PPS计数 | 同 TIME |
| 4 | `sample0[63:0]` | 本包首个 TIME 样本索引 | 产生本频谱块的 PFB 帧样本索引 |
| 5 | `frame_id[63:0]` | TIME 包帧号 | SPEC 包帧号 |
| 6 | `{seq_no[31:0], product_offset[31:0]}` | 低16 bit为`global_input0`，高16 bit为0 | `product_offset=chan0` |
| 7 | `{chan_count, time_count, ninput, payload_format}`，每项16 bit | `{0, 64, 8, 0}` | `{256, N, 8, fmt}` |
| 8 | `{scale_id[31:0], payload_bytes[31:0]}` | `payload_bytes=8192` | 同 TIME |
| 9 | `{product_id, nchan, block_index, block_count}`，每项16 bit | 全0 | `{0xf101+fmt, 4096, 0..15, 16}` |
| 10 | `{pfb_taps[15:0], fft_shift[15:0], spec_status_flags[31:0]}` | 全0 | 当前PFB/FFT参数与状态 |
| 11 | `{spec_sample_rate_hz[31:0], scale_mode[15:0], clip_mask[7:0], reserved[6:0], spec_half_band}` | 全0 | 频谱采样率、缩放和路由半带标志 |
| 12 | `sync_generation[63:0]` | 同步代号 | 同 TIME |
| 13 | `sync_observation_tag[63:0]` | 观测标签 | 同 TIME |
| 14 | `sync_metadata[63:0]` | `{signal_chain_tag, schedule_tag}` | 同 TIME |
| 15 | `sync_status[63:0]` | `{mts_result_id, scheduled_sync_status}` | 同 TIME |

TIME 基础头版本为2；当 `sync_generation != 0` 时，RTL 把 `version` 置为3，并启用
word 12..15 的调度同步扩展。SPEC8 始终包含调度字段。早期解析器曾把 word 15 的
低32 bit称为 `header_crc`；当前线上没有独立 header CRC，该位置属于
`sync_status`，不能再单独做 CRC 校验。

公共枚举和标志：

- `epoch_mode=0/1/2`：外部 PPS、仅内部时间、scheduled TAI。
- `payload_format=0`：每个复数值为 little-endian `i16 I` + `i16 Q`。
- `flags[0..5]`：依次为 time valid、internal epoch、QSFP link up、UDP dry-run、
  ADC clip、FIFO overflow；其余位保留。
- `seq_no` 和 `frame_id` 均按各自产品的已发送 UDP 包逐包递增。

## TIME payload

TIME payload 是64个连续的1024-bit science beat。每个 beat 含4个时间子样本、
每个子样本含8路复数输入，所以一个包对每路提供 `64 * 4 = 256` 个复样本。

每个复数值占4 byte：

- byte `0..1`：little-endian signed `i16 I`
- byte `2..3`：little-endian signed `i16 Q`

同一个64-bit payload word装相邻两路：低32 bit是偶数通道，高32 bit是奇数通道。
对 `beat b`、子样本 `s=0..3` 和输入 `ch=0..7`：

```text
word64      = b * 16 + s * 4 + floor(ch / 2)
byte_offset = 128 + word64 * 8 + (0 if ch is even else 4)
I           = le_i16(byte_offset + 0)
Q           = le_i16(byte_offset + 2)
```

TIME 的 `sample0` 是本包第一个样本在 `320 MS/s` RFDC 复基带时基上的索引。
API 的 `sample_rate_msps` 只决定 PL 采样步长：

| `sample_rate_msps` | 相对320 MS/s的步长 `decim` | 有效复采样率 | 相邻满包的 `sample0` 差 |
| ---: | ---: | ---: | ---: |
| 320 | 1 | 320 MS/s | 256 |
| 160 | 2 | 160 MS/s | 512 |

包内第 `b * 4 + s` 个逻辑样本的绝对索引为：

```text
sample_index = sample0 + (b * 4 + s) * decim
```

TIME 接收机应同时检查 `seq_no`、`frame_id` 和上述 `sample0` 增量。任何不连续都应
标记为 gap，不得在显示或后处理时插值掩盖。

## SPEC payload

## SPEC8

源码目标为 core `0x0001003b`。Agent 在能力中声明 `spectrum_quality`，模式为
`t510.spec-quality.v1`。实际部署须核对固件、Agent 和接收端的共同合同。
历史 SPEC7 的高位含调试信息，不可按新语义解读。头长、数据布局、端点和包率均不变。

### 每谱质量

T0 使用 Word 10 低 32 位（UDP 载荷偏移 80）。Ti（i 从 1 起）使用相应描述符
字 3 的低 32 位（偏移 128×(1+i)+24）。量化掩码所在的 Word 11 或描述符字 4 紧随其后。
掩码最低位为 ADC0，最高位为 ADC7。

| 位 | 含义 |
|---|---|
| 31..29 | 保留，必须为零 |
| 28 | 结构故障锁存，等于 bit 3 |
| 27 | 掩码可信，必须与 bit 28 互反。置位不保证各掩码为零 |
| 26..19 | 各路 XFFT 的 OVFLO，覆盖整个 4096 点变换 |
| 18..11 | FIR 增益后进入 FFT 前的 IQ16 饱和，本谱任一 I 或 Q 越界即置位 |
| 10..8 | PFB 有效、半带抗混叠、旧 FFT-only 标志 |
| 7 | FFT 输入停顿，置位时 bit 28 必须为 1 |
| 3 | 结构故障摘要，不再混入数值溢出 |
| 其余低位 | 保留原运行状态 |

FIR 与 FFT 掩码对同一谱的 16 块相同。FIR 标记指该次滤波的输出，无需再扩展八个窗口。
它不检测模拟 ADC 削波或后续相位补偿饱和。Word 11[15:8] 仅覆盖本谱本频块的低位宽量化饱和。
接收端应逐谱检查结构、身份、补偿与覆盖，再按三个掩码的并集排除涉及相应输入的基线样本，
按实际参与积分的样本数计权。相邻谱和无关输入独立判断。

TLAST、停顿、帧队列或数据对齐故障使掩码失去可信度。结构故障须按数据通路故障处理，
不可当成单路异常继续使用。保留位或互检关系错误应拒收。AXI 累计计数和内部状态仍用于健康诊断，
不能用历史累计值替代当前谱的标记。

### 输出量化与时间聚合

生产流只发送 SPEC8。位宽唯一决定谱数 N，IQ16 为 1，IQ8 为 2，IQ4 为 4。
基础头为 256 B，每个后续时间点追加 128 B，全部描述符在科学数据之前。
每包恰有 8192 B 科学数据，最大 IPv4 数据报 8860 B，整条链路推荐 MTU 9000。
每块板的 16 个端点使用相同位宽，频道、输入、时间、身份和补偿标志沿用原布局。
每个 ADC 的 I/Q 共用右移量。以下按 little-endian u64 解释。

| 格式 | Word 7 低 16 位 | Word 9 高 16 位 | 数据字节 | UDP 载荷字节 | 单个复数 |
|---|---:|---:|---:|---:|---|
| IQ16 | 0 | 0xf101 | 8192 | 8448 | 小端 i16 I 后接小端 i16 Q |
| IQ8 | 1 | 0xf102 | 8192 | 8576 | i8 I 后接 i8 Q |
| IQ4 | 2 | 0xf103 | 8192 | 8832 | 单字节，低四位 I，高四位 Q，均为补码 |

IQ16 使用原始尺度字段。IQ8 和 IQ4 将 Word 11[31:16] 的 scale_mode 设为 0x0101。
Word 8[63:32] 的 scale_id 等于八个四位移位量拼接，ADC0 在最低四位，ADC7 在最高四位。
Word 11[15:8] 为本谱本频块量化饱和掩码，位 8 对应 ADC0，位 15 对应 ADC7。其余保留位为零。
掩码可逐谱变化，不参与尺度身份，不改变补偿有效性。时间流保持原格式。
接收端应同时验证格式、产品、尺度模式、维度和实际长度。全部位宽均需下游升级至 SPEC8 后联调。

对原有相位补偿后的有符号 IQ16 分量 x，令 s 为本路移位量。
取绝对值除以 2^s 并四舍五入，半整数远离零，恢复符号，饱和至 [-128,127] 或 [-8,7]。
s 为零时只执行饱和。复数偏移为 `header_bytes + ((time_idx*256+local_bin)*8+adc)*(4 >> payload_format)`。
低位宽使用 T510_DIGITAL_SCALING_V3，SPEC 电压增益除以 2^s，TIME 增益不变。
恢复原 IQ16 名义单位时，电压乘以 2^s，基线 i,j 的可见度乘以 2^(s_i+s_j)。
量化误差和饱和损失无法逆转。不同位宽或移位量的观测需重新确认标定和背景身份。

### 逐谱描述符与接收规则

基础头记录 T0，Word 7 的 time_count 为 N，Word 8 的 payload_bytes 恒为 8192。
第 i 个附加谱（i=1..N-1）的 16 个小端 u64 从 UDP 载荷偏移 128×(1+i) 开始。

| 描述符字 | 对应基础头字 |
|---|---|
| 0 | 高32位取 Word 15 低32位，低32位取 Word 1 低32位 |
| 1..4 | Word 2、3、10、11 |
| 5..12 | Word 16..23 |
| 13..15 | Word 29..31 |

其余字段共享。每谱时间为 sample0+i×stride，320 MS/s 时 stride=4096，160 MS/s 时为8192。
禁止跨接收会话、观测、时间映射和格式拼包。逐谱解读模型、过渡、无效与量化掩码。
同一时间点的16块独立验覆盖，跨积分边界时分别入桶。seq_no 和 frame_id 按物理包递增，
连续全路由时同端点递增16，sample0 递增 N×stride。丢一包对应 N 个时间点的一个频块缺失。

STOP 与 ABORT 均立即清空，不补零、不发短包。尾谱最多 N-1 个，另计未完成谱、已成组缓存及 FIFO 清空。
快照随命令2同步返回，32位统计按模计数，新观测清零。提交 FIFO 不能证明下游已收到。

[IQ16](../tests/data/spec8-iq16.bin)、[IQ8](../tests/data/spec8-iq8.bin)、[IQ4](../tests/data/spec8-iq4.bin)
为 RTL 仿真的原始 UDP 载荷，不含网络头。测试使用合成状态位，仅验证传输。
第 i 谱标记 FIR ADC i、FFT ADC (7−i)。用 python.packet.decode_spec8 解码。首谱 sample0=137438953472，模型 ID 从 7 起逐谱递增，
每谱 2048 个复数。逐样本参考算法见 [向量测试](../tests/test_t510_spec_quant.py)。

### 控制与回执

从 `GET /api/v2/interferometer/capabilities` 查询 spec_quantization。
在已有 `POST /api/v2/receiver/configuration` 的完整请求中加入以下可选字段，沿用原控制权和操作身份。

```json
{"spec_quantization":{"bits":8,"shift_bits":[4,4,5,4,3,4,5,4]}}
```

省略整个字段时提交 IQ16 和八个零。显式配置要求八个 0..15 整数，IQ16 仅允许零。
接收停止、解除预约、清空模型队列后方可配置。GET 同路径读取硬件生效参数与 clipped_complex 快照。
每路 64 位饱和计数使用十进制字符串，I 或 Q 超界时该复数计一次，新观测清零。
写入超时按原 operation_id 对账。硬件回读仅代表板内生效，外部收包和观测质量需分别核验。

| AXI-Lite 偏移 | 含义 |
|---|---|
| 0xD100 | 只读能力标识 0x53515138，缺失时拒绝配置 |
| 0xD104 / 0xD108 | 影子格式编号和八路移位量 |
| 0xD10C | 写 1 提交，写 2 采集计数快照。读 bit0 忙、bit1 允许配置、bit2 确认翻转 |
| 0xD110 / 0xD114 | 数据时钟域生效格式和移位量 |
| 0xD118 | 控制拒绝计数 |
| 0xD11C | 当前已满缓存组数 [1:0]、峰值 [3:2]、聚合故障 [4] |
| 0xD120 / 0xD124 | 已提交发送 FIFO 的物理包数、接收完整谱数 |
| 0xD128 | 最近清空时的完整尾谱数 [1:0]、部分谱内已完成频块数 [5:2]、存在部分谱 [10] |
| 0xD12C | 最近清空时已成组但尚未提交 FIFO 的物理包数 |
| 0xD130 / 0xD134 | FIFO 清空次数、聚合错误次数 |
| 0xD140..0xD17C | ADC0..7 的快照，每路低 32 位在前 |

标准测试向量见 `tests/test_t510_spec_quant.py`。极值 I/Q 的 IQ16 字节为 00 80 ff 7f，
零移位饱和后的 IQ8 为 80 7f，IQ4 为 78。RTL 测试使用 `scale_id=0xfecba980` 与完整 16 块递增字节流。

### 默认 IQ16 产品 FENGINE_IQ16

- `nchan=4096`
- `block_count=16`
- 每包 `chan_count=256`
- `time_count=1`
- `ninput=8`
- `payload_format=0`（IQ16）
- `pfb_taps=8`
- `spec_status_flags[10]`（PFB active）必须为1
- `spec_status_flags[8]`（旧 FFT-only 标志）必须为0

每包只携带完整4096-bin频谱的一个连续块：

```text
block_index = 0 .. 15
chan0       = block_index * 256
global_bin  = chan0 + chan_idx
```

payload 顺序是 time-major、channel-major、input-minor。对
`time_idx=0..time_count-1`、包内 `chan_idx=0..chan_count-1`、
`input=0..ninput-1`：

```text
complex_index = (time_idx * chan_count + chan_idx) * ninput + input
byte_offset   = header_bytes + complex_index * 4
I             = le_i16(byte_offset + 0)
Q             = le_i16(byte_offset + 2)
```

当前参数给出 `1 * 256 * 8 * 4 = 8192 B`。接收机用 `block_index` 建立16-bit
coverage mask；只有0..15全部出现，才构成完整4096-bin频谱。SPEC8 按 `floor(frame_id / block_count)` 与包内谱序号归组，因此同一完整频谱的16个块必须连续发送，
并保持 `seq_no/frame_id` 逐包连续。

SPEC 的 bin 保持 FFT 原始顺序。令 `k=global_bin`、`Fs=spec_sample_rate_hz`：

```text
signed_bin = k                    , k < 2048
             k - 4096             , k >= 2048
baseband_hz = signed_bin * Fs / 4096
rf_hz       = center_hz + baseband_hz
```

`Fs` 在当前模式下为160 MHz或320 MHz，对应 bin 宽分别为39.0625 kHz和
78.125 kHz。`sample0` 仍来自320 MS/s复基带时基；它用于标识产生该PFB帧的输入
时间位置，不能换算为3.84 GHz ADC索引。

`spec_status_flags[9]`表示160 MS/s路径的 anti-alias 滤波活动，bit 10表示当前
固定8-tap PFB产品有效；bits 7..0保留PFB运行状态。`spec_half_band`是按
`chan_split`生成的路由元数据，不改变 `global_bin` 或上述频率公式。

## 接收端最低校验

无论 TIME 还是 SPEC，接收端至少应执行：

1. 校验 magic、stream_type 和协议版本。TIME 接收 v2/v3，SPEC 只接收 v8。
2. 按格式核对产品编号、尺度、N、header_bytes 和实际 UDP 长度。
3. 校验 ninput=8、payload_bytes=8192，拒绝短包和额外字节。
4. TIME 校验固定64 beat及 sample0 步长。SPEC 校验 16×256×N、8-tap PFB 和逐谱块覆盖。
5. 对 `seq_no/frame_id/sample0` 或 SPEC coverage 的异常显式报告 gap/drop。

当前实现对应的权威代码是 `rtl/time_udp_cmac512.sv`、
`rtl/spec_udp_cmac512.sv`、`python/packet.py` 和
`rust/t510_time_rx/src/lib.rs`。

## 接收机内嵌科学监视器

`/api/measure/spec-stability`只是在 receiver 已接收并验证的 SPEC 包内抽取少量 bin；
它不增加包字段、端口、socket 或旁路数据流。每个被选 bin 的八路 IQ16 以一秒为桶，
保存样本数、I/Q和、功率和及功率平方和；可选通道对另存
`sum(x_a*conj(x_b))`与两路功率和。这些充分统计量用于计算 dBFS/bin、积分斜率、
Allan deviation、相位和相干度。正式任务仍必须同时核对 receiver/FPGA 的全局
drop、gap、FIR saturation、XFFT overflow与backpressure计数；监视器结果不能替代
这些硬门禁。

currentd的正式任务使用100 ms或1 s的`sample0`分桶，一次累计八路自相关和28对
复互相关，并通过`/api/measure/spec-stability/data`导出TIS1。该功能只增加receiver
旁路统计和证据格式；FPGA header、payload、端口映射与包长完全不变。

## 全频段自相关采集器

当前 receiver 在同一个 receiver 和同一个 `PACKET_FANOUT` 消费组内增加全频段自相关采集，
不打开第二个 UDP/AF_PACKET 消费者，也不改变上述线格式。已通过 SPEC 合同校验的包在各自
256-bin block worker 内累加全部 8 路 IQ16；网页 preview 仍是独立的低频率显示旁路。

- 武装：`POST /api/measure/autocorrelation`
- 状态：`GET /api/measure/autocorrelation/status`
- 显式中止：`POST /api/measure/autocorrelation/stop`
- 数据根目录：receiver 参数 `--measurement-root`，每个合法 `scan_id` 只能新建一次，禁止覆盖。

请求固定包含 `scan_id`、`tuning_id`、`duration_seconds`、`native_bucket_ms`、
`sample_rate_msps=320`、`center_mhz`，并可带 `expected_fft_shift` 和字符串 metadata。
原生桶支持10/20/50/100 ms；正式首选10 ms。开始和结束都使用共同的 `sample0` 桶边界，
主机时间只记录控制事件。越过正式 end 后仍观察8个谱帧组才封口，保证最后一个桶也受有界
重排窗保护。

落盘为标准 Zarr v2 directory store：A层保存原生桶 `mean_power_count2`，B层保存100 ms的
`mean_i_count_100ms`、`mean_q_count_100ms`、`m2_power_count4_100ms`和
`clip_count_100ms`。`n_valid`、逐桶质量JSONL、gap range、chunk journal、逐文件SHA-256
和最终manifest同时保存。完整扫描即使整桶无有效帧，也会在质量账本中写出
`valid_frames=0`和实际`missing_frames`；缺失浮点数据使用Zarr NaN fill且`N_valid=0`，
永远不填功率零。已经提交质量行后才到达的duplicate/late包另存到只追加的
`arrival_events.jsonl`，按`bucket_index, block_index`与逐桶质量行合并，不能静默丢弃。
原生和100 ms质量行还保存桶内`spec_status_flags_or`，用于按曝光桶审计PFB/XFFT状态。
遇到writer队列溢出、配置身份变化或显式中止时，采集标为failed并封存未完成manifest；
不得把中断segment静默续写成同一数据集。

## 当前数值身份

历史 `CORE_VERSION=0x00010037` 使用 v2/v3 头。current `0x0001003b` 默认使用IQ16 payload和原数字尺度，SPEC使用v8的可变长度头。`fft_shift`
仍是实际 XFFT 缩放调度 `0x0556`，不能用它编码 PFB 增益。新 core 的 8-tap 系数仍为
Q1.17，FIR 累加器在 IQ16 对称舍入前右移 16 位；相对 v34，此处电压尺度增加 2 倍。
RFDC 八路 QMC 使用增益 `16383/8192`、禁用相位校正、零偏置，并通过 TILE 事件更新。

仅凭 UDP 包不能确定 RFDC QMC 设置。新采集 manifest 必须保存配置时及采集前后实际回读
的 `digital_scaling`，包括 core、profile、八路 QMC、TIME/SPEC 实际增益、完整 DSA、PFB 输出移位和 FFT 调度；身份缺失、
前后变化或不匹配时不得按 current 数值身份解释。`python/t510_scaling.py` 提供严格校验及
receiver 现有字符串 metadata 字段的序列化，不改变线上数据包版本。

和历史基线比较时，TIME 电压增益为 `g*time_gain`，SPEC 电压增益为 `2g*spec_gain`，其中 `g=16383/8192`。
1 倍基准及 50 Ω ADU 对照见[增益说明](GAIN_CONTROL.md)，新身份为 T510_DIGITAL_SCALING_V2，历史 V1 原样解释。
电压除以对应增益，功率除以增益平方，ADC 对复可见度除以两路增益乘积；功率的 Allan
方差除以增益四次方。已除以均值平方的归一化 Allan 方差不再次缩放。保留原始 count
与统一尺度两套结果，尺度变化本身不构成科学性能改善。

## SPEC固定补偿字段（v4起）

公共 word 0..15 的字段位置保留；历史v4的word 0为`version=4, header_bytes=160`，current为`version=7, header_bytes=128*(1+N)`。
调度同步字段仍在 word 12..15；TIME 的版本选择与布局保持不变。

| Word | 内容 |
| ---: | --- |
| 16 | `correction_id`，uint64，板内单调递增 |
| 17 | `model_tag`，uint64，全局模型标签 |
| 18 | `effective_sample0`，uint64，首次完整使用该模型的 PFB 逻辑参考时间 |
| 19 | 高32位 `configuration_crc32`，低32位 `correction_flags` |

所有扩展按 little-endian 发送。CRC 为 `zlib.crc32(LE32(Fs_Hz) + 8 × (LE_i32(delay_Q16.16), LE_u32(phase_turns_Q0.32)))`。
复位模型0使用硬件精确 unity，其配置 CRC 字段为0；后续模型采用上述计算。
flags：`1=VALID`、`2=TRANSITION`、`4=HISTORY_SHORT`、`8=SATURATED`、`16=FAULT`。
只有 flags 恰好为1才进入有效统计。历史 v2/v3 映射为模型0、tag0、CRC0、有效。
16块必须共享板号、模型编号、tag、CRC、effective_sample0、sample0；不得跨模型拼谱。
不同块的饱和标志可不同，接收机排除对应无效数据；正式测量遇到无效帧或身份变化则报告失败。

IQ16 SPEC数据偏移由实际`header_bytes`计算：v8 IQ16 与历史 v6 为256、v5为192、v4为160、v2/v3为128：
`byte_offset = header_bytes + (local_bin * 8 + adc) * 4`。
PFB 跨模型窗口仍发送，包号与时间连续；公共4100有效样本等待只增加处理延迟，
`sample0` 仍表示补偿后共同逻辑参考时间，单位为320 MS/s原始 tick。
数值符号和手动实验见[固定补偿说明](CORRECTION.md)。

## current SPEC v8独立模型与时间身份

word 20..23沿用v5的模型区间和源身份；word 24..31在v6新增。全部为little-endian uint64。

| Word | 内容 |
| ---: | --- |
| 20 | 接收模型 `model_reference_sample0` |
| 21 | 接收模型 `model_valid_until_sample0` |
| 22 | `source_epoch` |
| 23 | `source_model_id` |
| 24 | `receive_session_id` |
| 25 | `time_mapping_id` |
| 26 | `time_anchor_sample0` |
| 27 | `time_anchor_tai_seconds` |
| 28 | `time_anchor_tai_fraction_ns`，小于10⁹ |
| 29 | `source_reference_sample0` |
| 30 | `source_valid_until_sample0` |
| 31 | 高32位时间／输入标志，低32位源质量标志 |

时间标志低三位分别表示TAI、simulated、relative，必须恰选一种；bit8表示DAC环回绑定。
接收会话与时间映射ID必须非零。环回数据还要求源质量恰为VALID、源epoch及model ID非零，
并且sample0在对应源区间内；外部输入不借用源身份。所有块的独立身份必须一致。
完整时间、绑定和生效合同见[独立控制](independent_control.md)。
