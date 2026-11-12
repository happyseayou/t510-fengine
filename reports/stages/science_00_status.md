# 单音科学模拟与连续跟踪：当前状态

2026-11-12：范围为单板八路180／220／240MHz单音、160／320MS/s；宽带资格pending。三仓库候选及历史证据保留，core39／SPEC v5候选由[构建合同](../../config/t510/current_build.json)描述；发布仍以[core38清单](../../config/t510/current_release.json)为准。

软件：Hub、受管X及Board Agent current已部署；数据库／原程序已备份。GPU整数一致与≥1.2×实时负载门禁通过。板上仍运行core38，core39未发布；新增Agent取消确认／owner释放补丁尚待随新固件交付，[针对检查87项PASS](../../build/science-fengine-agent-review-20261111/result.json)。

Hub→F固定补偿→X真实相关[软件交接队列](../../build/science-software-20261111T081918Z/state.json)7/7自动通过：[固定闭环摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。仅证明320／220MHz固定接口与符号；连续跟踪及人工签核pending。

core39最新[完整GUI链](../../build/science-tone-verified-20261112T095500Z/state.txt)FAILED于布局后资源门禁：CLB 45,920／53,160（86.38%），超过85%预算；布局完成但尚未布线，没有本轮routed时序或新bitstream。相对上轮CLB增加954、总LUT减少235，说明局部逻辑减少未转化为物理占用改善。40项科学软件／RTL步骤、13项数字门禁及两组真实XFFT／官方模型均PASS。[失败复核](../../build/science-packing-20261112/failure-review.json)及[独立报告／检查点副本](../../build/science-tone-verified-20261112T095500Z/review-snapshot/manifest.json)保留。

当前候选：CORDIC坐标加减映射到DSP ALU；相同整机综合选项下，[单路对照](../../build/science-packing-20261112/resource-comparison.json)LUT 5,167→1,707、FF 2,362→832、CARRY8 463→95、48个DSP均为PREG=1。32位内部运算、18位Q16系数、26拍延迟、每拍吞吐、时钟约束及85%布局预算保持。[16,384相位向量／侧带检查](../../build/science-packing-20261112/unit-results.json)及[49项单测](../../build/science-packing-20261112/python-checks.log)PASS；[实际DSP综合网表](../../build/science-packing-20261112/netlist-sim/result.json)同样通过16,384向量、固定延迟与复位／clear清空检查。布局超预算新增placed检查点，失败文件改为独立副本并验证后续重写不影响证据。修复提交`1a6ccaa`；[新完整GUI链](../../build/science-tone-verified-20261112T140657Z/state.txt)已[确认健康启动](../../build/science-tone-verified-20261112T140657Z/healthy-handoff.json)：armed=1，memory_synth Running synth_design；完整验证→综合→实现→bitstream自动接续、失败即停。按规则停止轮询并交还控制；局部综合改善不代表整机时序通过。

完成仍需：新固件数字／物理门禁及发布、160／320完整单音自动资格（186阶段／3122秒正式录制）、独立复读和Hub人工复现签核；未达到条件不放宽阈值、不回退。标准入口见[控制合同](../../docs/science_control.md)，源和校时见[寄存器合同](../../docs/science_source_registers.md)。
