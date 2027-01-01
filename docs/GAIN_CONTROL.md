# 可调增益与 50 Ω ADU

接口：`GET /api/v2/gain`、`POST /api/v2/gain`。数字倍率独立控制 TIME 和 SPEC 的每个 ADC；ADC0～7 对应 tile=`adc//2`、block=`adc%2`，同路 I/Q 共用倍率。

## 倍率与读数

**1 倍是当前默认数字尺度**，包含固定 QMC `16383/8192`、PFB 基础 shift16 和 FFT `0x0556`。设置 `spec_gain=2` 是在此基础上再放大两倍。

50 Ω 目标是 **I、Q 各分量标准差约 10 ADU，验收 8～12 ADU**。ADU 是输出 IQ 数字计数；这里不是均值、峰值、复 RMS 或每个样点的范围。SPEC 对每路 I/Q 分别检查全频标准差中位数及 global_bin 3134、3182、3328，保留逐 bin 带通差异。

| API 倍率 | TIME I/Q 标准差 ADU | SPEC 全频 I/Q 标准差中位数 ADU | 证据 |
|---|---|---|---|
| 0.5 | 约 4.11～4.60 | 约 4.00～4.36 | 线性预测 |
| 1 | 8.211～9.195 | 8.005～8.720 | 历史实测 |
| 1.2 | 约 9.85～11.03 | 约 9.61～10.46 | 线性预测 |
| 2 | 约 16.42～18.39 | 约 16.01～17.44 | 线性预测 |
| 4 | 约 32.84～36.78 | 约 32.02～34.88 | 线性预测 |

历史条件为独立八路 50 Ω、320 MS/s、中心 200 MHz、板载 TCXO、DAC 静音，来源见[科学复评](../reports/stages/36_02_science_evaluation.md)。表中的非 1 倍数据是当时的预测，不是当时的实测。Stage 37 新固件在相同名义条件下的实际倍率扫描见[Stage 37 ADU 实测](../reports/stages/37_01_adu_measurement.md)：1.2 倍的 TIME、SPEC 中位数和三个指定 bin 均满足 8～12 ADU；1 倍本次有 ADC3 的 SPEC 中位数略低于 8 ADU。预测要求输入、DSA 和配置相同且无削顶；低倍率存在舍入误差。默认仍为 1 倍，不自动改成 1.2 倍。

逐路建议：`新倍率 = 当前倍率 × 10 / 实测标准差`，再按 1/4096 量化。TIME/SPEC 分开计算，应用后重采并分别核验 I、Q；不以平均值掩盖某分量或指定 bin 不达标。DSA 改变后重新测量噪声，不能按其衰减倍数推算整个接收链的底噪。数字读数放大不表示 ADC 灵敏度提高。

## 调用

数字倍率 1/16～16，量化步进 1/4096，就近取值且中点向上（例如 1.2 实际为 4915/4096=1.199951171875）。DSA 为 0～27 dB 整数。参数省略保持原值，完整 configure（包括重加载 PL 的 clock-preserving 模式）恢复八路 TIME/SPEC=1、DSA=0 dB。普通 STOP/START 和 Agent 重启不改设置。

先停止接收机采集，再停止板卡并确认没有 armed 的 scheduled sync，然后：

```bash
python3 scripts/t510_agent_client.py stop
python3 scripts/t510_agent_client.py gain-set gain.json
python3 scripts/t510_agent_client.py gain
# 确认 valid=true；准备并启动接收机后：
python3 scripts/t510_agent_client.py start --board-id 1
```

`gain.json`：

```json
{
  "expected_board_id": 1,
  "receiver_stream_accepting": false,
  "channels": [{"adc": 0, "time_gain": 1.2, "spec_gain": 1.2, "dsa_db": 0}]
}
```

一次列出八路即可批量设置。响应包含 requested、各路实际 time_gain/spec_gain、寄存器 time_code/spec_code、完整 dsa、配置摘要、饱和计数以及标为历史参考的 ADU 信息。GET 不进行观测或自动调节。
示例板号 `1` 对应当前实验室板；其他板应使用其实际回读的 `board_id`。

DSA 与 FPGA 不能原子写入。软件在任何硬件修改前记录 APPLYING；超时、中断、部分失败或回读漂移使 START/SYNC ARM 被拒绝，直到完整 configure。失败不自动回写旧值。配置时接收机必须停止接收，成功后由调用者显式 START。

## 数值及记录

TIME 在分流后、打包前乘增益；SPEC 在 PFB 宽位累加结果量化前乘增益。全精度乘积对称四舍五入，中点远离零，输出限制在 [-32768,32767]。每路统计实际截断的 I/Q 分量数；计数饱和至 UINT32_MAX，不回绕。流清理会清计数，因此采集控制者必须在 STOP 前封存采集后快照。

`T510_DIGITAL_SCALING_V2` 保存固定 QMC、TIME/SPEC 寄存器码及 DSA。TIME 电压尺度为 `QMC*time_gain`，SPEC 为 `2*QMC*spec_gain`；功率除以电压尺度平方，互相关除以两路尺度乘积，功率 Allan 方差除以四次方。DSA 单独保存，不作为数字单位因子。旧 V1 数据保持原解释。

每次采集将实际 digital_scaling、配置摘要、前后增益与饱和快照存入 manifest；前后尺度变化拒绝作为单一配置数据集。背景 configuration_sha256 必须包括新增增益与 DSA；本次增益 API 返回的摘要只覆盖增益子配置，不能替代包含时钟/MTS/频段的完整背景配置摘要。

## 寄存器

| 地址 | 含义 |
|---|---|
| 0xE400 | bit0 提交忙；bit1 shadow dirty；bit2 计数快照忙 |
| 0xE404 | 写 1 提交两组 shadow；写 2 捕获两域计数快照 |
| 0xE420 / 0xE440 | TIME / SPEC shadow，各八个 32 位寄存器 |
| 0xE460 / 0xE480 | TIME / SPEC 已提交 bank，各八个寄存器 |
| 0xE4A0 / 0xE4C0 | TIME / SPEC 计数快照，各八个寄存器 |

倍率寄存器是无符号 Q5.12，合法码 256～65536。bank 在请求至 ACK 期间保持稳定；仅两域 ACK 返回且无 dirty 才能启动。current 源码身份为 0x00010038，新增固定补偿但保留 1 倍数字尺度；新产物需重新构建和资格验证。历史 0x00010037 的结果见[执行报告](../reports/stages/37_00_execution_index.md)，不得作为新版本资格证明。

## 外场 ADC 诊断

能力字段 `operations.adc_diagnostics`。当前打流控制者调用 `POST /api/v2/diagnostics/adc`，带齐 `X-Science-Owner`、`X-Science-Generation`、`X-Science-Observation`、`X-Science-Operation`。请求体只含整数 `expected_board_id`，取硬件回读板号，不能从管理 IP 推断。每次采样分配新的操作 ID。每次请求都会重新触发预览，无持久操作回执，超时记为缺测。板上不保存原始样本和诊断序列。

响应 `t510.adc.v1` 回显控制身份、板号、`profile`、`gain_valid`、`gain_sha256`、逐路 `gains`。按以下三个时间范围解读 `channels[0..7]`。

- `sample0` 为预览首样本的十进制字符串。`sample_rate_hz` 为预览口报告的全速采样率。每路 `count=1024`，320 MS/s 下约 3.2 µs。取样在 RFDC 数字处理之后、TIME/SPEC 数字增益之前。`iq` 给出 I/Q 均值、总体标准差、绝对峰值、复峰值、复 RMS 及峰均功率比 dB，单位为数字码值和 dB。全零时 `papr_db=null`，I/Q 未同时启用时 `active=false, iq=null`。
- `fir_clip_before/after` 为预览调用前后两次快照中该 ADC 的 PFB FIR 饱和分量累计数。两次读数间隔覆盖软件等待及搬运时间，不能除以 1024 当作削波率。`fir_clip_delta` 在无 SPEC、回退、达到 0xffffffff 时为 null。跨请求比较只用同一连续流内的 after 值。停流前取最后一次，重启、换配置、计数回退或封顶后不得直接相减。
- `rfdc.raw` 使用 [AMD GetIntrStatus 返回掩码](https://github.com/Xilinx/embeddedsw/blob/xilinx_v2022.2/XilinxProcessorIPLib/drivers/rfdc/src/xrfdc_hw.h)。`adc_overrange`、`adc_overvoltage`、`datapath_overflow` 和 `data_overflow` 是中断状态。读取不清除。置位可能早于本次观测，未置位不能排除前端压缩或瞬态削波。驱动读取失败时 `available=false`，标志为 null。不能据此计算 ADC 削波率。

外场由 Hub 在每档衰减和增益稳定后、停流前分别采样，保存请求及响应时间、实际工作点、天线或负载、前端和录制标识。采样与续填共用板端锁，优先续填，避免并发轮询。同一档由 X 记录 SPEC8 的逐路 FIR、FFT、量化受影响谱数及总谱数，保留频谱与丢包统计。用观测身份和时间映射关联，不能把预览首样本直接当作发生溢出的谱号。

上板验收时先比较启用采样前后的续填余量、SPEC 序列连续性及丢包，再核对八路接线与统计、与板上驱动原始读数对照、验证停止后拒绝抓取。未完成实测前不作科学合格判定。

## 热启动与在线模拟衰减

`GET /api/v2/capabilities` 的 `result.operations.resident_control` 给出常驻控制开关 `enabled` 和热路径命令 `commands`。开启时增益读写、预约准备、ARM、ABORT、接收模型提交和 DSA 共用受监督的串行 Python 进程。完整 configure 仍会失效旧句柄。每次请求检查当前 PL 身份，所有权、时钟和硬件读取不跨请求复用。进程可用不代表已经预热。

停流的 `POST /api/v2/gain` 在 prepared、armed、已选择预约或打流时拒绝。目标与当前有效回读一致时返回 `changed=false`，只读取计数快照。只调整 DSA 时不提交数字增益。切换数字增益仍需停流和解除预约。

### 在线 DSA 请求

当前控制者先核实全部受影响的接收机已隔离，停止发布和录制受影响的数据，再向已预约并正在打流的板卡发起 `POST /api/v2/gain/dsa`。能力见 `result.operations.online_dsa`。F 只验证调用方的显式隔离声明，不能直接验证 X 的状态。接收机不支持事前隔离时，使用停流接口。

请求头为 X-Science-Owner、X-Science-Generation、X-Science-Observation 和 X-Science-Operation。每次新操作分配规范 UUID，沿用当前接收会话和 owner。以下字段中的板号、会话和摘要需要按实测替换。

```json
{
  "expected_board_id": 124,
  "receiver_isolated": true,
  "session_id": "83",
  "expected_configuration_sha256": "<GET /api/v2/gain 的 configuration_sha256>",
  "channels": [{"adc": 0, "dsa_db": 6}, {"adc": 7, "dsa_db": 12}]
}
```

每次提交 1～8 路不同 ADC，仅接受 0～27 dB 整数衰减。变更前后均核对接收模型、时钟、硬件采样计数、时间映射和预约身份。板卡逐路写入并回读八路，跨路和跨板不具原子性。回执 `t510.dsa.v1` 包含以下字段。

| 字段 | 含义 |
|---|---|
| session_id、time_mapping_id、sync_generation、epoch_raw_sample0 | 同一次预约和接收会话的硬件绑定，64 位值均为十进制字符串 |
| changed_adc_mask | bit n 对应 ADC n，0 表示未改衰减 |
| before_configuration_sha256、configuration_sha256、channels | 原摘要、新摘要及八路增益回读 |
| before_sample0、after_sample0 | PPS 快照中的当前 ADC 计数减去观测 epoch 原始计数，单位为 320 MHz tick。两次锁存覆盖全部 DSA 写入与回读 |
| effective_sample0、settling_verified、hardware_quality_marker | 分别为 null、false、false。硬件未测量模拟稳定时刻，SPEC8 无 DSA 切换标记 |

禁止直接以 after_sample0 恢复科学积分。需另行验证模拟稳定、在途数据、接收延迟与 PFB 窗口的保护范围，重新绑定增益和标定身份。没有通过这些验证时维持隔离，停流后重新建立观测。超时或回读不符时保持隔离，用 `GET /api/v2/operations/{uuid}` 对账，禁止盲重放。部分写入不回滚，增益状态 FAULT 或 APPLYING 时必须受控停止并完成重新配置。

### 验收

1. 记录冷、热两组 Agent 日志里的命令耗时和 `control_phase`，区分连接、硬件、快照、归档与 Hub 往返时间。单板热增益写入目标 1 秒内，需用实测分位数确定调度裕量。
2. 四板分别核实 PPS、MTS、参考锁定和预约 generation。ARM 时目标至少领先两个 PPS，首样本按各板共同对齐规则选择，模型必须在释放前提交。遇到超时先核对原操作。
3. 隔离下切换单路和八路 DSA，确认数字倍率、会话、时间映射、SPEC 序列、模型续填和未改动通道均符合预期。保留 X 实收质量和外部信号阶跃测量，验证完成前不认定在线科学切换合格。
