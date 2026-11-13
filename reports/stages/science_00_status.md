# 单音科学模拟与连续跟踪：当前状态

2026-11-14：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

最新[完整GUI队列](../../build/science-tone-verified-20261113T094258Z/state.txt)FAILED于bitstream前时序门禁；源／科学／数字及两组真实XFFT官方模型PASS。[物理复核](../../build/science-architecture-review-20261113/review.json)：WNS −0.328ns、TNS −256.451ns、2,549 setup失败端点、hold失败0、路由错误0；CLB 82.14%、BRAM 76.76%，局部BRAM 100%且存在level 6长线拥塞。[报告/DCP独立快照](../../build/science-tone-verified-20261113T094258Z/review-snapshot/manifest.json)保留；core39未发布。

[结构分析](../science_timing_architecture_review_20261113.md)后已实现首轮结构优化：输出CDC分离544位稳定描述与160位逐拍状态，保持4096拍容量；PFB参考参数单独读取、八tap身份比较分级寄存。[内部合同](../../docs/science_metadata_transport.md)；[针对验证PASS](../../build/science-descriptor-20261114/result.json)：XPM队列／SPEC打包、1007组窗口及45项门禁测试。新增输出CDC≤144块BRAM物理门禁（原192），实际资源与时序待整机复核。粗延迟局部路径和单音源后续按新报告评估；本轮未改约束、吞吐或科学功能。修改提交`43463ea`；[新完整GUI队列](../../build/science-descriptor-verified-20261113T194218Z/state.txt)已武装并[健康启动](../../build/science-descriptor-verified-20261113T194218Z/healthy-handoff.json)，当前交还时为源存储综合，自动接续科学／数字／真实XFFT→综合→实现→bitstream，失败即停。已停止轮询，等待用户确认完成或要求继续后复核；新资源及时序结果pending。

完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
