# Stage 37：DSA 受控单音逐路进度

2026-09-23。SSA3032X Plus TG 固定请求 130.078125 MHz、Zero Span、−20 dBm，经 XQY-PS2-DC/3-SE 功分器：OUT1 一次只接被测 ADC，OUT2 接 50 Ω 终端，其余七路分别独立 50 Ω。每路在 DSA 20、23、27 dB 下分别采 TG 关闭/开启谱；改 DSA 前先关闭 TG，停流写入并回读。以 bin 3199～3203 的 TG 开启功率减去同档 TG 关闭功率，计算相对 20 dB 的净单音功率变化。仪器请求电平不等于 ADC 连接器的绝对功率。

| ADC | 20 dB 主峰 bin | 23 相对 20 dB 实测 | 23 dB 误差 | 27 相对 20 dB 实测 | 27 dB 误差 | 最大 IQ16 绝对值 | 结论 |
|---:|---:|---:|---:|---:|---:|---:|---|
| 0 | 3201 | −2.796 dB | +0.204 dB | −6.584 dB | +0.416 dB | 5,558 | PASS |
| 1 | 3201 | −2.901 dB | +0.099 dB | −6.803 dB | +0.197 dB | 5,172 | PASS |
| 2 | 3201 | −2.893 dB | +0.107 dB | −6.806 dB | +0.194 dB | 5,090 | PASS |
| 3 | 3201 | −2.983 dB | +0.017 dB | −7.018 dB | −0.018 dB | 5,150 | PASS |
| 4 | 3201 | −3.117 dB | −0.117 dB | −7.207 dB | −0.207 dB | 4,798 | PASS |
| 5 | 3201 | −2.783 dB | +0.217 dB | −6.674 dB | +0.326 dB | 5,269 | PASS |
| 6 | 3201 | −2.922 dB | +0.078 dB | −6.887 dB | +0.113 dB | 5,266 | PASS |
| 7 | 3201 | −2.933 dB | +0.067 dB | −6.900 dB | +0.100 dB | 5,040 | PASS |

ADC0 [原队列](../../build/dsa-tone/current-20260923-adc0-run01/state.json) 与 [详细报告](37_03_dsa_tone_adc0.md)；ADC1 [原队列](../../build/dsa-tone/current-20260923-adc1-run01/state.json)；ADC2 [原队列](../../build/dsa-tone/current-20260923-adc2-run01/state.json)；ADC3 [原队列](../../build/dsa-tone/current-20260923-adc3-run01/state.json)；ADC4 [原队列](../../build/dsa-tone/current-20260923-adc4-run01/state.json)；ADC5 [原队列](../../build/dsa-tone/current-20260923-adc5-run01/state.json)；ADC6 [原队列](../../build/dsa-tone/current-20260923-adc6-run01/state.json)；ADC7 [原队列](../../build/dsa-tone/current-20260923-adc7-run01/state.json)。八条队列均正常退出、状态 PASS，共 48 次 TG 开/关抓包，每次均为 66 个完整连续全频帧，完整性错误为空、数字增益饱和增量为零。源开启时被测路主峰均在 bin 3201；ADC7 的单音高于局部谱底 39.27～46.35 dB。相对理论差值 −3/−7 dB 的误差均在预设 ±1.5 dB 门限内。

ADC7 收尾后在线复核：TG 关闭、板卡停流、DAC mask=0、八路 DSA=27 dB。八路 20/23/27 dB 受控单音响应均已分别实测；0～19 dB 低衰减档未在单音下验证，因为现有 TG 最低请求功率为 −20 dBm，且无外接衰减器。各档八路独立 50 Ω 噪声基准另见 [37_02_dsa_noise_baseline.md](37_02_dsa_noise_baseline.md)。

其后已在 TG 关闭、板卡停流条件下将八路 DSA 恢复为 0 dB，TIME/SPEC 倍率保持 1，详见[最终恢复记录](../../build/dsa-tone/current-20260923-final/restore.json)。2026-09-24 用户确认 ADC7 已接回独立 50 Ω，八路负载接线恢复；软件不能独立检测终端阻抗。
