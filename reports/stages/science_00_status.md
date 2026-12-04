# 独立虚拟源与干涉仪控制台：当前状态

2026-12-03 新板 `192.168.100.130` 已部署与 117 字节一致的 current Agent、Python 与
bit/HWH，根文件系统扩至约 29 GiB，管理 MAC 固定为 `b2:6e:21:6b:d4:1f`，DHCP
绑定与两次系统重启检查通过。板号 130；板载 TCXO、160 MS/s、200 MHz 的 bootstrap →
clock-preserving CONFIGURE 路径通过，四 ADC MTS latency 均为 492，重启后四 DAC
均为 32（首次为 72，catalog DAC target=-1，不代表跨启动确定延迟）。当前停流、DAC
关闭、watchdog 健康。full CONFIGURE 重写 LMK 后的 DAC 0 state 6 复位超时仍待修复；
断电冷启动、外部参考、多板同步及新板数据面未验收。启动方法见
[部署手册](../../docs/t510_pynq_deployment.md)，[验收证据](../../build/board/latest/evidence/board-130-setup/result.json)。

2026-12-01：current为core `0x0001003a`、SPEC v6；固件SHA `7ef66a016641d4f9f3e02147f3956287dcb2870d5b3f79ac1032eff30c4c2bee`。Hub两块式控制台、独立DAC源及F／X生命周期已上线。部署基线已保存为`cc7520c`；本轮整理demo-ant源码、旧工具及文档，不更换运行服务或固件。

已通过：160／320生命周期、500 ms录制及整数复读；220 MHz五状态定量验证，最坏相位误差分别0.3235°／0.3594°，最低相干幅度>0.99997；320人工现象核验完成。控制恢复发布后，实板请求断连、120秒录制中控制代理暂停12秒及短测单文件封存通过。

本次320 MS/s、220 MHz、500 ms交互录制完成28800秒，封存和整数完整性复读PASS；观测窗口缺包、缺谱、解析、GPU和接收丢弃错误增量为0。该结论不等于所有频点／全部科学资格完成。F已停流、DAC关闭、X空闲，Hub及监控服务保留运行。

按用户指令取消观测后的单文件合并，父子队列终态为CANCELLED，观测PASS原记录保留。已删除179.73 GB未完成合并文件及28800个原分片（358.41 GB）；参数、事件、manifest、复读摘要与清理回执保留。原始全频相关数组已不存在，不能再从它们独立复算。

交付索引见[Stage 37b](37b_00_status.md)及[三组件收尾清单](science_01_closeout.md)；直接持续写单个HDF5尚未实现。其他频点、宽带、真实UTC／天线和多板资格不计入本轮完成范围。

证据：[观测与复读汇总](../../build/current-closeout-20261201-01/observation-review.json)、[清理回执](../../build/current-closeout-20261201-01/data-cleanup.json)、[运行状态](../../build/current-closeout-20261201-01/runtime-status.json)、[仓库盘点](../../build/current-closeout-20261201-01/repository-inventory.json)、[控制恢复合同](../../docs/CONTROL_RECOVERY.md)、[任务页](http://192.168.100.192:8090/)。已通过的原证明见收尾清单，失败日志保留原目录。
