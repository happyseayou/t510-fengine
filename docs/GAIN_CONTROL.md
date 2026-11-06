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
