# SPEC6 逐 ADC 输出量化

2026-12-20，F-engine 已实现每板 IQ16、IQ8、IQ4 和每路 0..15 位右移。IQ16 默认直通。固件已导出并在 F1、F130 上完成外部 10 MHz 联调安装，两板保持停流。

- [协议与控制](../../docs/t510_udp_payload_v2.md)及[标准向量](../../tests/test_t510_spec_quant.py)
- [XSim 量化全值域、跨时钟域和整包回归](../../build/specq-p4/result.json)与[核心顶层展开](../../build/specq-core1/result.json)通过。
- [Python](../../build/specq-py2.log)通过 741 项，跳过 9 项。[Rust Agent](../../build/specq-agent.log)通过 27 项。
- [构建复核](../../build/specq_gui_20261220_02/review.json)通过。787 项源码指纹一致，28 项数字门禁通过。[真实 XFFT](../../build/specq_gui_20261220_02/real-ip/results.json)在 iteration 用例中比对 65,536 个复数值，差异为零。
- [候选 bitstream 和物理报告](../../build/specq_gui_20261220_02/final-artifacts/)已归档。WNS 41 ps，WHS 9 ps，TNS 和 THS 均为零。布线错误为零，三级 CASC-31 检查均通过。综合较上一版增加 9,468 LUT 和 9,430 寄存器，DSP、BRAM 和 URAM 数量不变。

仍有 Vivado 12-1790 评估许可提示及 TIMING-9、10、18、24、28 方法学警告。待核实许可、完成发布资格及低位宽端到端实测。

## 双板回读

两板分别通过外部参考短 MTS discovery 和 fixed。首次配置的状态回读失败，已通过软件维护入口修正 Agent 导入并独立核实生效状态，未重放配置。两板固件 SHA-256 均为 `e92596aff9703a470272116d502bc8611efeec476cda1032284191ab1df03b2d`，IQ16、移位全零、SPEC 增益 0.5，PPS 与外部参考锁定。未验证低位宽实流。

[双板对账](../../../Center-HUB/build/specq-board-20261220-01/reconciliation.json) · [软件维护](../../build/specq-agent-fix-01/)
