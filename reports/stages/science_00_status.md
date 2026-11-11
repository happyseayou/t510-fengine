# 科学模拟与连续跟踪：当前状态

2026-11-10调研结论：最新队列数字门禁及两组真实XFFT PASS，但22:34因全局拥塞直接布线失败；LUT62.91%、CLB93.65%、DSP89.70%、BRAM90.28%，无合格新固件。局部资源下降未改善整机占用，下一步应先做整机物理归因与预算，再按严格幅度界限无损压缩DAC源算术、评估FIR成对DSP加法、精简逐帧元数据通路，并采用拥塞导向的受控实现策略。本轮只调研、归档和提出方案，未修改实现或提交新构建。

已实现候选：v5/192-byte SPEC、模型队列与硬件期限、连续F旋转、八路共同DAC源、独立DAC/ADC抓取、时间映射与Board Agent所有权接口；Hub四工作区、同epoch跟踪模式预约、不可变描述符证据、独立科学复核，以及X受管执行、精确有效时间区间和尾部封存。

已通过短检查：定点/CORDIC参考、1024组RTL系数与元数据逐值比较、v5全部16块及8192-byte载荷检查、独立时钟域抓取、队列/期限/PFB元数据，以及完整顶层编译与展开；X 63项Rust与14项浏览器场景通过。证据见[执行端复核](../evidence/science-integration/execution-review.json)、`build/science-top-preflight/`、`build/science-units/`及`build/science-packet-short/`；源端见[源寄存器和验证说明](../../docs/science_source_registers.md)。这些结果不替代完整资格。

待办：按调研方案先确认最新热点的模块归属及全IP链接后的资源预算；候选通过数字与物理推进条件后再提交完整GUI构建链，随后进行160/320实机资格、独立复读及Hub人工签核。新硬件目标`0x00010039`见[候选身份](../../config/t510/current_build.json)；[发布清单](../../config/t510/current_release.json)仍准确描述已发布的core38固件。

当前队列已失败：[GUI状态](../../build/science-verified-20261110T102145Z/state.txt)、[本轮现场](../../build/science-verified-20261110T102145Z/failure-artifacts/manifest.json)。方案、幅度界限、备选路线及官方资料见[整机可布线性调研](../evidence/science-integration/routability-plan-20261110.json)。非法路由的时序及旧报告不作为验收结论；时钟、时序约束、科学门限及已发布服务未改变。

标准入口与交付顺序见[科学控制合同](../../docs/science_control.md)；统一离线门禁为`scripts/t510_science_gate.py`，已接入原GUI完整构建队列。

移交依据：原37b完整性队列五步PASS，900秒独立错误计数增量为零、HDF5复读PASS，人工验收仍pending；[原队列复核](../evidence/science-integration/previous-integrity-queue.json)。
