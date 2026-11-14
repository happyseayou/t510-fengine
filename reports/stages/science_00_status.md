# 单音科学模拟与连续跟踪：当前状态

2026-11-14：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

最新[完整GUI队列](../../build/science-descriptor-verified-20261113T194218Z/state.txt)于11月14日08:59 FAILED，停止于bitstream前时序门禁；科学／数字及两组真实XFFT官方模型PASS，core39未发布。[物理复核](../../build/science-descriptor-verified-20261113T194218Z/review.json)：WNS −0.829ns、TNS −5347.925ns、18,614 setup汇总失败端点，hold失败0、路由错误0；相比上一轮−0.328ns／−256.451ns／2,549明显退化。[报告/DCP快照](../../build/science-descriptor-verified-20261113T194218Z/review-snapshot/manifest.json)已保留。

`43463ea`的[描述队列/PFB流水化](../../docs/science_metadata_transport.md)功能门禁通过：输出CDC由192降至132块BRAM（−31.25%），整机BRAM由829降至769（71.20%）、CLB由82.14%降至81.38%；资源减少未解决时序，仍有level 6长线拥塞。现有报告最差路径转为CMAC复位释放→粗延迟寄存器CLR（−0.829ns，94.3%布线延迟）；另有模型时间→粗延迟有效性13级组合路径（−0.723ns）及复位→输出FIFO使能路径。此为报告抽样，未穷举18,614端点。已实现第二轮候选：CMAC域21路本地复位同步释放，将历史不足标志合并移至已有extra1级，拆开模型选择/历史检查/汇总组合链，不增加数据延迟或放宽约束。[针对队列](../../build/science-reset-local-20261114/targeted/queue-state.json)与[构建门禁测试](../../build/science-reset-local-20261114/unit-results.json)留存；修改提交`8bae8c7`；[新完整GUI队列](../../build/science-reset-verified-20261114T023641Z/state.txt)已[健康启动](../../build/science-reset-verified-20261114T023641Z/healthy-handoff.json)，交还时为源存储综合，已武装全部科学/数字/真实XFFT→整机综合→实现→bitstream，失败即停。四项针对RTL及45项门禁测试PASS，独立顶层烟雾仿真仍在运行并保留；完整队列内仍有顶层及全部数字门禁。已停止轮询，待用户确认完成或要求继续后复核，新时序结论pending。


完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
