# 单音科学模拟与连续跟踪：当前状态

2026-11-12：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

core39上一[完整GUI链](../../build/science-tone-verified-20261111T145450Z/state.txt)FAILED于bitstream前时序门禁：CLB 44,309／53,160（83.35%）通过85%预算，合法布线路由错误0；最终WNS −0.247ns、TNS −140.517ns、setup失败1967端点，WHS +0.004ns、hold失败0。该版34项科学门禁、13项数字RTL及两组真实XFFT／官方模型通过。[失败报告及检查点](../../build/science-tone-verified-20261111T145450Z/review-snapshot/manifest.json)已独立保留，无合格新bitstream。

[全部失败端点诊断](../../build/science-timing-20261112T042000Z/summary.json)完成：模型读取609端点，371条路径起于两项FIFO的冗余计数位。当前候选增加系数写本地副本、模型／旋转器BRAM落地流水，并将该FIFO计数收敛为2位；每拍吞吐、样本时间、数据／模型侧带及门槛保持。[短检查PASS](../../build/science-timing-20261112T042000Z/unit/result.json)：粗延迟序列／背压、旋转数值／饱和／生效时间、双时钟全部模型字段、复位、DAC控制和Vivado严格编译。[新完整GUI链](../../build/science-tone-verified-20261112T043100Z/state.txt)已确认健康启动（armed=1，memory_synth Running synth_design）；验证→综合→实现→bitstream自动接续、失败即停。[GUI确认](../../build/science-tone-verified-20261112T043100Z/healthy-handoff.json)后按规则停止轮询并交还控制。整机时序改善尚未验证。

完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
