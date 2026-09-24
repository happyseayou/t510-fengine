# Stage 37：50 Ω 条件下的 DSA 噪声基准

2026-09-23。八路 ADC 各接独立 50 Ω 负载，SSA3032X Plus 的 TG 输出关闭。板载 TCXO、320 MS/s、中心 200 MHz、DAC 静音、TIME/SPEC 数字倍率均为 1。每档 DSA 对八路同时设置并回读，TIME_ONLY 和 SPEC_ONLY 分别重新完整 configure、停流应用 DSA、START、抓取原始 UDP PCAP、STOP。设置为 0、20、23、27 dB，共 8 个采集相位。原队列 [state.json](../../build/dsa-noise/current-20260923-01/state.json) 和逐 ADC 数据 [dsa_noise_table.json](../../build/dsa-noise/current-20260923-01/dsa_noise_table.json)；表文件 SHA256 为 `035e501c8635bb391b13ced5b24b818c94bba0431b70e35ff1bcac02350d8e93`。

| DSA | TIME I/Q 标准差范围 (ADU) | SPEC 全频 I/Q 标准差中位数范围 (ADU) |
|---:|---:|---:|
| 0 dB | 8.519～9.380 | 8.210～9.041 |
| 20 dB | 7.567～8.720 | 7.275～8.398 |
| 23 dB | 7.307～8.373 | 7.280～8.221 |
| 27 dB | 7.782～9.012 | 7.439～8.642 |

每个相位均 PASS、完整性错误为空、逐路数字增益饱和增量为零；每档 TIME/SPEC 各保存约 549 MB 原始 PCAP，SPEC 使用 4096 个连续完整全频帧。结束后硬件强制 STOP 与 DAC 静音回读成功；在线复核显示 `streaming=false`、DAC mask=0、增益状态有效，八路 DSA 停留在 27 dB。SSA 的 `:OUTPut?` 回报 `0`，TG 仍关闭。

这些是各 DSA 档在 50 Ω 输入时**分别实测的系统噪声**。它们不随 DSA dB 值单调下降，因此不能将 0 dB 噪声表按模拟衰减比例换算到其它档。受控单音衰减响应尚待接线后实测；该表不证明 0～27 dB 的单音传输函数。
