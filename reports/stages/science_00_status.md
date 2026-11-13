# 单音科学模拟与连续跟踪：当前状态

2026-11-13：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

最新[完整GUI队列](../../build/science-tone-verified-20261113T094258Z/state.txt)FAILED于bitstream前时序门禁；源／科学／数字及两组真实XFFT官方模型PASS。[物理复核](../../build/science-architecture-review-20261113/review.json)：WNS −0.328ns、TNS −256.451ns、2,549 setup失败端点、hold失败0、路由错误0；CLB 82.14%、BRAM 76.76%，局部BRAM 100%且存在level 6长线拥塞。[报告/DCP独立快照](../../build/science-tone-verified-20261113T094258Z/review-snapshot/manifest.json)保留；core39未发布。

[结构分析与调整方案](../science_timing_architecture_review_20261113.md)：整体互连和局部硬资源压力显著，最差路径还包含10–13级组合控制及不利时钟偏斜；不能继续只修最差单条路径。优先拆分逐帧描述和数据流水线、压缩704位输出CDC侧带的重复存储，再做粗延迟局部分区流水线及热点布局；单音源仍占约3.4万LUT，后续按资源归因评估。当前分析基于最差10条最终路径及资源/拥塞/路由日志，未枚举全部失败端点。本次只分析及记录，未改RTL/约束、未提交新构建；保留当前功能、吞吐及验收门槛。

完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
