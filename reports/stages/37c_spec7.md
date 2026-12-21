# SPEC7 多谱聚合

2026-12-21，基线 2d0c334。F-engine 仅发送 SPEC7，每包 IQ16、IQ8、IQ4 分别携带 1、2、4 个时间点。F Agent 使用 Hub 第 3 版公共合同。

- [协议与向量](../../docs/t510_udp_payload_v2.md)及[解码测试](../../tests/test_t510_spec_quant.py)。三档 RTL 输出与 X-engine 测试向量相同。向量仅验证传输。
- [物理复核](../../build/spec7_gui_20261221_01/review.json)通过。布局 CLB 84.11%，WNS 38 ps、WHS 9 ps，TNS、THS 和布线错误均为零。保留 Vivado 12-1790 许可提示及 TIMING-9、10、18、24、28 警告。
- [真实 XFFT](../../build/spec7_gui_20261221_01/real-ip/results.json)比对 65,536 个复数，差异为零。[数字门禁](../../build/spec7_gui_20261221_01/digital-results.json)及[独立 RTL](../../build/spec7_gui_20261221_01/real-ip/independent/result.json)通过。[Python](../../build/spec7_gui_20261221_01/python-final.log)通过 746 项、跳过 9 项，[Rust](../../build/spec7_gui_20261221_01/agent-final.log)通过 27 项。
- [导出状态](../../build/spec7_gui_20261221_01/export-state.txt)及[离线打包进度](../../build/spec7_gui_20261221_01/offline-package/progress.json)。以[打包终态](../../build/spec7_gui_20261221_01/offline-package/result.json)的 PASS 为准。仅作板上联调候选，未部署，两种参考时钟均待重新验证。
