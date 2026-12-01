# 三组件收尾清单（2026-12-01）

状态：demo-ant收尾完成。已保存交付基线`cc7520c`，清理旧运行分支与一次性编排，离线验证通过；本轮仅本地提交。Center-HUB和X-engine不在本次修改范围，本次未重新构建FPGA、发布或发起观测。

## 已部署能力与入口

| 组件 | 本轮交付范围 | 入口／当前状态 |
| --- | --- | --- |
| Center-HUB | 两块式控制台：独立虚拟源与干涉仪；共同阵列／时间、独立源与接收目标、唯一控制者、模型续传及操作回执对账 | [Hub](http://192.168.99.119/?tab=science)；current容器健康 |
| F-engine／Board Agent | core `0x0001003a`、SPEC v6；独立源／接收队列，连续单音、粗细delay与中心phase补偿；请求断连后保留硬件事务 | 板端192.168.100.117；停流、DAC关闭 |
| X-engine／面板 | 受管接收、4096 bin／36项整数相关；500 ms落盘产品、1 s合并、身份检查和复读；受管面板只读 | [SPARK面板](http://192.168.100.162:8080/)；服务运行、接收／writer空闲 |

固件SHA：`7ef66a016641d4f9f3e02147f3956287dcb2870d5b3f79ac1032eff30c4c2bee`。
已部署控制软件的构建／发布证据保存在`build/current-control-resilience-20261201-05/`；仓库HEAD与未提交清单见[仓库盘点](../../build/current-closeout-20261201-01/repository-inventory.json)。HEAD不代表全部已部署代码，交付时须绑定实际源码及二进制清单。

## 验证结论

- [160／320生命周期](../../build/current-console-delivery-20261129-08/review.json)、[320五状态定量](../../build/current-independent-quantitative-review-20261130-01/quantitative.json)、[160五状态定量](../../build/current-independent-quantitative-160-20261130-01/quantitative.json)已通过；220 MHz，DSA 6 dB，DAC 25%，数字增益1。320人工现象核验完成。
- [短测控制断连](../../build/current-control-resilience-20261201-05/fault-after.json)与[短测录制／复读／封存](../../build/current-control-resilience-20261201-05/short/result.json)通过。
- [本次8小时](../../build/current-closeout-20261201-01/observation-review.json)：320 MS/s、220 MHz、500 ms、interactive模式；28800秒，录制封存及整数复读PASS。接收缺包、缺谱、重对齐丢弃、重复、解析、内核／环形缓冲丢包与GPU错误增量均为0；4568个无效帧单独保留计数，未混入有效统计。
- 整数复读核对manifest SHA、类型／形状、数据时间、有效计数、自功率、相关约束及精确积分合并；它不是从原始IQ重算GPU或独立天文模型的完整科学验收。
- 已存复读摘要：各路最大功率跨度0.1682 dB，各对最大展开相位跨度0.8467°，最大首尾相位变化0.1480°。这些是该工作点实测漂移，不等于独立理论误差。

## 录制与清理的实际边界

500 ms是落盘产品积分间隔，模型边界仍保留分段；X原生按1秒文件原子落盘。此前`--single-file`由外部脚本在结束后合并，直接持续写一个HDF5尚未实现，不列为已交付功能。

用户取消本次后处理后，完整任务标记CANCELLED，8小时录制PASS不变。已删除未完成`observation.h5.partial`及本次全部28800个分片，逻辑大小合计538.14 GB；[清理回执](../../build/current-closeout-20261201-01/data-cleanup.json)与[合并取消回执](../../build/current-closeout-20261201-01/consolidation-cancelled.json)可核查。manifest、设置、事件、选定bin预览和通过摘要仍在；全频数组不可再独立复算。未删除其他实验。

## 收尾顺序与待办

1. **已完成盘点**：运行组件、停止状态、证据和删除范围已对齐；任务页不再显示本次合并运行中。
2. **代码交付**：demo-ant保存交付基线并精简旧控制／一次性队列。源码清理后的离线结果见[清理证据](../../build/current-repository-cleanup-20261201-01/)；不将旧实机证明转称为清理后已部署验证。
3. **操作文档**：以Hub为日常入口；[科学控制入口](../../docs/science_control.md)、[独立控制合同](../../docs/independent_control.md)、[控制恢复](../../docs/CONTROL_RECOVERY.md)说明范围和恢复方式。Hub和X各自文档在相邻仓库维护。
4. **未完成项**：直接单文件写盘、180／240 MHz完整资格、160长期资格、全部负对照／故障覆盖、真实UTC、共同宽带、真实天线和多板；本次220 MHz模拟时间观测不替代这些资格。
5. **Git**：用户已授权本轮demo-ant提交；仅本地提交，不push。其他仓库未包含在授权范围内。
