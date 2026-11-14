# 单音科学模拟与连续跟踪：当前状态

2026-11-14：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

最新[完整GUI队列](../../build/science-reset-verified-20261114T023641Z/state.txt)于11月14日15:26 FAILED于bitstream前时序门禁；科学/数字/真实XFFT官方模型及独立顶层烟雾均PASS，core39未发布。[物理复核](../../build/science-reset-verified-20261114T023641Z/review.json)：WNS −0.256ns、TNS −255.411ns、2,631 setup失败端点，hold/route错误0；相比上轮−0.829ns/−5347.925ns/18,614改善。复位相关检查通过（TX异步组WNS +0.111ns）；剩余setup失败全在322.266MHz TX域。CLB81.26%、BRAM71.20%，输出CDC仍为132块BRAM；[报告/DCP快照](../../build/science-reset-verified-20261114T023641Z/review-snapshot/manifest.json)已保留。

[架构复核与建议](../science_receive_architecture_20261114.md)：保留描述队列及本地复位，优先评估将四样本并行粗延迟/逐帧模型移回既有80MHz采样域，使用独立描述CDC接高速PFB/FFT/旋转；80MHz×4保持320MS/s，不能简单扩宽深FIFO或直接跨域读活动身份。现有最差路径含URAM重排、宽描述CE及时间范围判断；[最终DCP端点审计](../../build/science-architecture-20261114/classification.json)完成：2,631个端点中粗延迟1,503、PFB909，故迁移粗延迟不能单独保证整机闭合。重构需先通过跨域/样本/身份/背压门禁，再提交整机GUI完整队列；已开始重构：新增输入侧描述CDC（1024位IQ＋64位逐拍时间＋32位标志，1312位参数独立队列），[80MHz→高速域XPM针对验证PASS](../../build/science-domain-split-20261114/input-cdc/results.json)。新模块尚未接入生产顶层；下一步迁移粗延迟/模型及状态握手，随后处理PFB控制路径、做完整数字门禁。未改时序约束、未重启构建或发布固件。

完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
