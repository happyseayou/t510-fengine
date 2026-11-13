# 单音科学模拟与连续跟踪：当前状态

2026-11-13：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

core39最新[完整GUI链](../../build/science-tone-verified-20261112T140657Z/state.txt)FAILED于bitstream前setup门禁：[最终复核](../../build/science-timing-20261113/review.json)WNS −0.172ns、TNS −256.854ns、3,306失败端点；hold失败0、路由错误0。宽带源实例移除门禁通过，CORDIC DSP优化已落实，CLB由86.38%降至80.35%（42,716／53,160）；单音发生器无失败端点。此前科学／数字门禁及两组真实XFFT／官方模型PASS。[失败报告和DCP](../../build/science-tone-verified-20261112T140657Z/review-snapshot/manifest.json)独立保留；core39尚未发布。

[全部端点分析](../../build/science-timing-20261113/endpoint-summary.json)表明2,908个端点（88%）来自PFB窗口元数据、FFT帧元数据和预取控制。当前修复：两处元数据RAM按64位分组寄存写入并提供待写数据直通，保持读取时刻；预取只在无效时预装、有效时冻结；TIME预取分组使能；SPEC输入／输出跨时钟FIFO分四组且共同握手。吞吐、sample0、身份和时序门槛不变。[短验证](../../build/science-timing-20261113/unit-results.json)PASS：多端口元数据13,960次整字比较、预取保持、TIME包、实际XPM两种生产宽度各1,100字／侧带／满队列／背压／复位／单组滞后，以及43项队列门禁单测。修复提交`78b013a`；[新完整GUI链](../../build/science-tone-verified-20261113T021515Z/state.txt)已[确认健康启动](../../build/science-tone-verified-20261113T021515Z/healthy-handoff.json)：armed=1，memory_synth Running synth_design，完整验证→综合→实现→bitstream自动接续、失败即停。已停止轮询并交还控制；完整PFB／真实XFFT及新布局布线仍待本轮验证。

完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
