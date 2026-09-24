# Stage 37：ADC0 DSA 受控单音验证

2026-09-23。用户确认接线：SSA3032X Plus TG OUTPUT → XQY-PS2-DC/3-SE IN，OUT1 → ADC0，OUT2 → 50 Ω 终端；ADC1～7 各自独立 50 Ω。SSA 经 SCPI 读回为 130.078125 MHz、Zero Span、TG −20 dBm，测试前后 TG 输出均关闭。板卡采用板载 TCXO、320 MS/s、中心 200 MHz、SPEC_ONLY、数字倍率 1、DAC 静音。仪器请求电平并非 ADC 连接器处实测功率。

原队列 [state.json](../../build/dsa-tone/current-20260923-adc0-run01/state.json) 为 PASS，systemd 单元 `t510-dsa-tone-adc0-20260923.service` 正常退出。每档先 TG 关闭抓谱，再 TG 开启抓谱；改 DSA 前先关闭 TG，所有设置均停流写入并回读。每次抓谱含 66 个连续完整全频帧，保留原始 PCAP、SHA256、增益/DSA 回读及前后状态。以 bin 3199～3203 五点功率之和减去同档 TG 关闭功率，计算相对 20 dB 档的功率响应。

| ADC0 DSA | 主峰 bin | TG 开启时主峰高于局部谱底 | 净单音功率 (count²) | 相对 20 dB 实测 | 理论差值 | 误差 | IQ16 绝对值最大值 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 20 dB | 3201 | 46.90 dB | 30,788,513.86 | 0 dB | 0 dB | 0 dB | 5,558 |
| 23 dB | 3201 | 44.02 dB | 16,174,080.12 | −2.796 dB | −3 dB | +0.204 dB | 4,034 |
| 27 dB | 3201 | 39.88 dB | 6,760,705.52 | −6.584 dB | −7 dB | +0.416 dB | 2,406 |

六次 TG 开/关采集均 PASS，完整性错误为空、SPEC 增益饱和增量为零，最大 IQ16 幅度低于 26,213 的本实验余量门限。源关闭时 ADC0 目标频带相对局部谱底约 −0.10～+0.30 dB；源开启时主峰均精确落在 bin 3201。上述误差均小于预设的 ±1.5 dB 单音响应门限。单音相对功率符合 DSA 增量的方向和量级；不把它解读为绝对输入衰减精度或 ADC 灵敏度变化。

结束时 TG `:OUTPut?` 回报 `0`，板卡 `streaming=false`、DAC mask=0、增益有效；八路 DSA 停在 27 dB。八路独立 50 Ω 的各档噪声基准见 [37_02_dsa_noise_baseline.md](37_02_dsa_noise_baseline.md)。本次只验证 ADC0 的受控单音响应，ADC1～7 的模拟衰减响应尚未逐路实测。
