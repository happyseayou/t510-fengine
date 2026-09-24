# Stage 37 验收与交接

2026-09-23。可调 TIME/SPEC 数字增益及逐 ADC DSA 已通过 current 固件、Board Agent `GET/POST /api/v2/gain` 和客户端发布。当前 bitstream core 为 `0x00010037`，SHA256 为 `df290a2bc1cb1ec2bbd486c2f5364e31c11b907b48e46e9926f6abdffc464e12`。倍率 1 是固定 QMC `16383/8192`、PFB shift16、FFT `0x0556` 之上的默认数字尺度。API 用法与“ADU 是 I/Q 分量标准差”的口径见[增益说明](../../docs/GAIN_CONTROL.md)。

## 验收结果

- RTL 增益/寄存器/背压/sample0 回归通过；两组真实 AMD XFFT 用例分别对两帧八路、65,536 个复数样本逐项位精确核对，差异为零。Vivado GUI 完整 synth→impl→bitstream 及导出完成，WNS +0.004 ns、WHS +0.010 ns、WPWS +0.052 ns，routing errors=0、实现 DRC 0 Errors。保留 `Vivado 12-1790` IP 评估许可证 Critical Warning；详见[执行索引](37_00_execution_index.md)。
- current 两类参考源均通过 40+40 MTS、各五种 60 秒模式及外部参考 scheduled PPS；原[资格队列](../../build/qualification/current-20260923-retry4/queue-state.json)状态 PASS，正式发布仅指向 current。
- 八路独立 50 Ω、DSA 0 dB 下，八种设置（1、0.5、1.2、2、4、1/16、16、逐路建议倍率）的 TIME/SPEC 共 16 相位均 PASS，原[倍率队列](../../build/adu-scan/current-20260923-02/state.json)与[逐 ADC ADU 表](../../build/adu-scan/current-20260923-02/adu_table.csv)保留原始抓包与预测误差。1.2 倍的 TIME I/Q 为 10.051～10.707 ADU、SPEC 全频 I/Q 中位数为 9.406～11.040 ADU，三指定 bin 全部在 8～12 ADU；逐路建议倍率复测也全部达标，饱和增量为零。1 倍本次 ADC3 SPEC 的 I/Q 中位数 7.932/7.930 ADU，未把历史 1 倍结论冒充本次实测。详见[ADU 实测](37_01_adu_measurement.md)。
- 八路独立 50 Ω 下分别保存 0、20、23、27 dB 的噪声基准，共 8 个 TIME/SPEC 相位全部 PASS；噪声不随 DSA 单调下降，因此不按 DSA 倍数外推底噪。详见[DSA 噪声表](37_02_dsa_noise_baseline.md)。
- SSA3032X Plus TG 130.078125 MHz、Zero Span、请求 −20 dBm，经功分器逐路接入。八路各自 20、23、27 dB 的受控单音响应全部 PASS：23 dB 相对 20 dB 实测 −3.117～−2.783 dB，27 dB 相对 20 dB 实测 −7.207～−6.584 dB，分别与理想 −3/−7 dB 相差不超过 0.217/0.416 dB。48 次 TG 开/关原始谱 SHA256 全部重新校验，合计 424,665,216 字节；主峰均为 bin 3201，无完整性错误或数字增益饱和，最大 IQ16 绝对值为 5,558。详见[八路单音表](37_04_dsa_tone_per_adc.md)。

## 范围与当前状态

模拟单音只实测 DSA 20、23、27 dB；0～19 dB 未用单音验证。现有 TG 最低请求功率为 −20 dBm、没有外接衰减器，不以高输入电平试低衰减档。API 的 0～27 dB 参数范围、数字倍率 1/16～16 与相关失败门禁由软件/RTL 回归覆盖；本单音实验不证明连接器绝对功率精度或所有 DSA 逐 dB 模拟误差。

ADC7 队列结束时八路 DSA 停在 27 dB。随后在 TG `:OUTPut?=0`、板卡停流且 DAC 静音条件下，经 `POST /api/v2/gain` 将八路 DSA 全部恢复 0 dB，TIME/SPEC 数字倍率仍为 1；[恢复记录](../../build/dsa-tone/current-20260923-final/restore.json)及回读均 PASS。2026-09-24 用户确认 ADC7 已从单音路径改回独立 50 Ω，八路独立负载接线恢复；此物理接线依据用户现场确认，软件无法直接检测终端阻抗。随后在线只读复核 TG 关闭、板卡 `streaming=false`、DAC mask=0、增益有效、八路 DSA=0 dB、TIME/SPEC 码均为 4096，接收机 0 包/秒。下一次完整 configure 仍会恢复同样的默认倍率和 DSA。

最终核验：48 份原始单音 PCAP 的文件长度与 SHA256 均与各队列记录一致；两种时钟参考的 current release 校验均 PASS，增益定向单元测试 9/9、仓库卫生测试 4/4、Markdown 链接及 `git diff --check` 均通过。
