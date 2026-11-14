# 单音科学模拟与连续跟踪：当前状态

2026-11-14：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

最新[完整GUI队列](../../build/science-reset-verified-20261114T023641Z/state.txt)于11月14日15:26 FAILED于bitstream前时序门禁；科学/数字/真实XFFT官方模型及独立顶层烟雾均PASS，core39未发布。[物理复核](../../build/science-reset-verified-20261114T023641Z/review.json)：WNS −0.256ns、TNS −255.411ns、2,631 setup失败端点，hold/route错误0；相比上轮−0.829ns/−5347.925ns/18,614改善。复位相关检查通过（TX异步组WNS +0.111ns）；剩余setup失败全在322.266MHz TX域。CLB81.26%、BRAM71.20%，输出CDC仍为132块BRAM；[报告/DCP快照](../../build/science-reset-verified-20261114T023641Z/review-snapshot/manifest.json)已保留。

[接收架构重构](../science_receive_architecture_20261114.md)已接入生产顶层：粗延迟/F模型/源有效性改用80MHz，输入描述CDC接高速PFB；输出身份采用独立快照ACK，接收丢样本锁存故障并请求STOP。PFB帧描述改由输入字握手捕获，饱和事件先寄存再计数。[内部合同](../../docs/science_metadata_transport.md)；[针对样本/CDC检查PASS](../../build/science-domain-integration-20261114/final-short/results.json)、[PFB控制与跨域快照日志](../../build/science-domain-integration-20261114/control/)、46项构建门禁测试PASS。新增32个URAM及模型寄存器80MHz归属、输入FIFO≤136块BRAM物理门禁。修改提交`e4970b1`；[完整GUI队列](../../build/science-domain-verified-20261114T125616Z/state.txt)已[健康启动](../../build/science-domain-verified-20261114T125616Z/healthy-handoff.json)，交还时为源存储综合，已武装全部科学/数字/真实XFFT→整机综合→实现→bitstream，失败即停。真实80MHz/322MHz、ADC不等待ready的[独立顶层烟雾验证](../../build/science-domain-integration-20261114/top-review/queue-state.json)继续运行，完整队列内也保留该门禁。已停止轮询，等待用户确认完成或要求继续后复核；数字全门禁及物理结果pending，未改时序约束、未发布固件。


完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
