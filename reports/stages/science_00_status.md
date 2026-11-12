# 单音科学模拟与连续跟踪：当前状态

2026-11-12：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

core39最新[完整GUI链](../../build/science-tone-verified-20261112T043100Z/state.txt)FAILED于bitstream前setup门禁：WNS −0.074ns、TNS −18.886ns、568失败端点，较上轮−0.247ns／1967端点改善；WHS +0.001ns、hold失败0，合法布线路由错误0，CLB 44,966／53,160（84.59%）通过85%预算。此前数值、数字RTL和两组真实XFFT／官方模型通过，仍无合格新bitstream。[失败报告及检查点](../../build/science-tone-verified-20261112T043100Z/review-snapshot/manifest.json)已独立保留。

[568端点完整诊断](../../build/science-timing-20261112T093000Z/summary.json)定位：系数计算入口150、PFB输入载荷164、模型读取74、模型时序控制51及XFFT40端点。当前候选增加系数入口寄存、八路本地复位与注册释放屏障，保留模型BRAM外部落地寄存；输入载荷允许仅在无效／末cell时预装，时间载荷与有效状态判断分离。样本时基、每拍吞吐、参数身份及全部门槛保持。[短检查PASS](../../build/science-timing-20261112T093000Z/unit/result.json)：1024系数及侧带、八路复位／错开配置／吞吐、23种载荷控制组合、参考时刻前帧／非法跳变／续段、双时钟全部模型字段，简化及真实FFT两分支严格编译。[新完整GUI链](../../build/science-tone-verified-20261112T095500Z/state.txt)已确认健康启动（armed=1，memory_synth Running synth_design）；验证→综合→实现→bitstream自动接续、失败即停。[GUI确认](../../build/science-tone-verified-20261112T095500Z/healthy-handoff.json)后按规则停止轮询并交还控制。当前候选物理收敛尚未验证。

完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
