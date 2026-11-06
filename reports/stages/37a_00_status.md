# Stage 37a：固定延迟与相位补偿

更新：2026-11-05。状态：构建、时序、数字验证、板载TCXO完整标准资格及自动补偿单音验收通过；用户确认已完成人工核对。本次工作台日志仅含320模式，完整双采样率三轮手动矩阵的留存证据尚未齐备，阶段正式收尾pending。
本阶段对应 `for_me.md` 的 Stage 37a，硬件身份为 `0x00010038`。
数值约定、API和单音步骤见[操作说明](../../docs/CORRECTION.md)。
实验含义见[交互示意图](../../docs/figures/correction_experiment.html)及[静态图](../../docs/figures/correction_experiment.png)：区分单音阶跃验证与反向补偿对齐；教学图不访问硬件。

| 验证项 | 当前状态 |
| --- | --- |
| 数字验证 | 10项RTL检查PASS；两组真实XFFT/官方模型共131,072个复数结果零差异 |
| routed时序 | WNS 0.000 ns、WHS 0.006 ns、WPWS 0.052 ns；工具负setup/hold查询均0条，路由错误0，bus-skew无违例；四份XDC未改变 |
| 资源与报告 | 粗延迟32个UltraRAM；BRAM占68.89%；DRC错误0，IP许可告警及DSP/CDC结构提示已保留 |
| current产物 | 原GUI完整链成功；标准导出、RFDC XCI/HWH与SHA校验PASS；板载TCXO标准资格及自动补偿验收通过，外部参考pending |
| 仿真优化 | 独立基准PASS并合入；同一混合用例93.6→33.7分钟（2.78倍），65,536个复数零差异且原样本逐字节相同；生产RTL令牌不变，正式资格仍保留两组用例 |
| 控制与接收 | 新首页按单路调参→两秒基线→理论/实测对比组织，八路设置与身份明细折叠；时间轴滑动30/60秒，基线/理论/模型切换标线，独立频谱预览；81项Rust、7组数值/并发、9组浏览器场景及真实板端只读页面检查PASS |
| 板端标准资格 | TCXO双PLL锁定、discovery 40/40、fixed 40/40及重复性PASS；五种合法模式各60秒门禁全部PASS，验收窗口传输gap/drop、解析错误及硬件门禁错误均0 |
| 自动补偿验收 | 11-02 17:04完成；320/160各6项×3轮，共36项PASS。最大相位误差分别0.121°/0.103°，最大功率变化0.040/0.024 dB，最低SNR 52.7/55.7 dB；验收窗口新增gap/drop、饱和及记录错误均0 |
| 手动测量 | 11-05用户确认人工核对完成；只读复核本次320工作台日志：12次参数提交均HTTP200，7,455个两秒比较窗口均PASS，最大相位误差0.397°。操作者确认与完整矩阵的机器证据分别记录；不据此宣称160手动验收或连续soak通过 |
| 待办 | 对齐完整双采样率、各项三轮手动矩阵的留存证据后正式收尾；按用户新增顺序先准备37b八路F–X联测，再进入38冷热源标定。外部参考与多板资格仍pending，自动条纹跟踪未实现 |

固件证据：[最终审阅与SHA](../../build/correction-build-20261101-02/final-review/audit.json)、[原构建终态](../../build/correction-build-20261101-02/state.txt)、[真实IP结果](../../build/correction-build-20261101-02/real-ip/queue-state.json)、[标准导出摘要](../../build/vivado/latest/reports/build_summary.txt)。失败及成功现场均已归档，实际bitstream SHA见current元数据。

优化证据：[基准报告](../../build/correction-sim-opt-20261101-01/benchmark-02/report.json)、[硬件令牌一致性](../../build/correction-sim-opt-20261101-01/production-identity.json)、[已合入记录](../../build/correction-sim-opt-20261101-01/applied.json)。快速档不能替代正式发布资格。

上板证据：[标准资格PASS](../../build/correction-hardware-20261102-02/qualification/queue-state.json)、[五模式摘要](../../build/correction-tone-repair-20261102-01/qualified-modes.json)、[自动单音终态PASS](../../build/correction-tone-20261102-03/queue-state.json)、[独立复核摘要](../../build/correction-tone-review-20261102-01/summary.json)、[36项精简CSV](../../build/correction-tone-review-20261102-01/summary.csv)。完整设置、回读、生效时间、原始行及JSON/CSV保留在原队列目录；历史失败现场不改写。

新版证据：[发布及验证摘要](../../build/correction-ui-redesign-20261103-01/summary.json)、[真实页面截图](../../build/correction-ui-redesign-20261103-01/live-desktop.png)、[当前就绪状态](../../build/correction-ui-redesign-20261103-01/ready.json)、[原实验记录保留凭据](../../build/correction-ui-redesign-20261103-01/prior-journal.json)。工作台 `http://192.168.100.162:8089/correction`，频谱/波形在 `/preview`；浏览器仿真场景及真板只读检查不代替手动验收。

慢漂移证据：[只读分析摘要](../../build/correction-phase-drift-20261103-01/summary.json)、[比较时间序列CSV](../../build/correction-phase-drift-20261103-01/trend.csv)。当前误差包含相对于历史基线的链路漂移；本次未改参数、重记基线或冻结校准，不将其直接归因于数字旋转器或温度。

人工确认与留存审计：[复核摘要](../../build/correction-manual-review-20261105-01/review.json)、[日志身份与模型分组](../../build/correction-manual-review-20261105-01/journal-summary.json)。原机日志继续保留，本次仅读取固定长度前缀并登记SHA256，未改板端或运行服务。

自动验收计数：累计 `sample0_gaps=1` 为验收前边界值，全程验收窗口增量0；不将历史累计数改写为0。

后续：核齐手动验收记录，仅补缺项；按用户新增的[37b八路F–X联测](37b_00_status.md)推进当前链路集成，随后进入Stage38参考接入与冷热源标定设计。动态几何模型、变化率和预约生效作为后续独立范围。
