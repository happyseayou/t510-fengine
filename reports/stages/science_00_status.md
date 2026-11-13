# 单音科学模拟与连续跟踪：当前状态

2026-11-13：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

core39最近完成布线的[完整GUI链](../../build/science-tone-verified-20261113T021515Z/state.txt)FAILED于bitstream前setup门禁：[最终复核](../../build/science-timing-20261113-afternoon/review.json)WNS −0.235ns、TNS −152.561ns、1,982失败端点；hold失败0、路由错误0、CLB 81.40%（43,274／53,160）。相较前轮3,306端点／TNS −256.854ns有改善，但最差裕量仍不合格。宽带源移除、科学／数字门禁及两组真实XFFT／官方模型PASS；[失败报告和DCP](../../build/science-tone-verified-20261113T021515Z/review-snapshot/manifest.json)独立保留，core39未发布。

[全部端点分析](../../build/science-timing-20261113-afternoon/endpoint-summary.json)：当前主要为SPEC载荷606、粗延迟332、其他PFB267、模型读取237、F模型211；DAC单音发生器无失败端点。本轮针对模型BRAM级联／描述符扇出、F模型宽使能、PFB预取和SPEC载荷使能做分组流水化；模型准备窗口、采样吞吐、sample0和时序门槛保持不变。粗延迟、IP及剩余路径仍须新整机布线复核，不能据短测宣称时序收敛。

[短验证](../../build/science-timing-20261113-afternoon/units/results.json)PASS：模型RAM全部地址／八分组／异步时钟24,584次比较、描述符完整复制、160／320八路数值与到期、五拍准备窗口、随机预取保持；[实际XPM SPEC v5整包](../../build/science-timing-20261113-afternoon/spec-packet/results.json)PASS（16块字节核对、背压和重启）。[构建／物理门禁44项单测](../../build/science-timing-20261113-afternoon/verification.json)PASS。新增布局后16个已寄存模型BRAM映射检查；RTL修复提交`33aa967`。

最新[队列](../../build/science-tone-verified-20261113T085854Z/state.txt)在离线源控制器测试FAIL，未进入整机综合／布线；GUI原impl失败和−0.235ns为前轮结果。[定位与验证](../../build/science-source-start-review-20261113/review.json)：测试仍按450拍提前启动，未适配模型读取流水线。现按完成复制指针及模型就绪等待，保留原预约时刻／超时边界，RAM仿真匹配三拍接口；正常启动、续段、到期与过早启动拒绝均PASS，控制／队列／门禁69项单测PASS。生产Agent已等待两端预取，无需改RTL或放宽验收；修复提交`516a68b`；[新完整队列](../../build/science-tone-verified-20261113T094258Z/state.txt)已[确认健康启动](../../build/science-tone-verified-20261113T094258Z/healthy-handoff.json)：armed=1、memory_synth Running synth_design，完整验证→综合→实现→bitstream自动接续、失败即停。停止轮询交还控制，新物理结果pending。

完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
