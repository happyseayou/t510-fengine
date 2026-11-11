# 单音科学模拟与连续跟踪：当前状态

2026-11-11：按已确认计划收敛为八路连续单音，宽带资格pending。三仓库旧候选已保存：F dd3abe7、Hub 8aadc47、X 6208f8f；11-10布线失败现场保留。

已完成候选修改：移除DAC宽带FIR／源环形缓存／分数延迟插值及旧ROM；增加180/220/240MHz、25%幅度的专用插值单音源、PRBS15校时及非科学有效性保护；F完整粗细补偿、连续CORDIC和v5保留。Hub及X接口、频点身份、界面和资格队列同步收敛。

软件交接基线的完整离线门禁34/34 PASS：三组件Python／Rust／网页、接收机、RTL数值／侧带／校时有效性及单音源检查通过，[证据](../../build/science-software-20261111T081918Z/offline/queue-state.json)。源严格单路相位界0.0211°，默认总基线预算0.0564°；最新插值位宽修改的完整门禁由新GUI链重跑，不能替代整机时序或实机资格。

部署：三端current软件安装、Hub镜像／SPARK编译、显式遗留占用对账与Hub启动受管X均通过；数据库和原程序已备份。GPU整数零差异、离线吞吐达到≥1.2×实时门槛。板端仍为已发布core38；core39局部资源优化已实测，整机布局／布线待重建，160/320新科学资格未执行。候选[身份](../../config/t510/current_build.json)，发布由[清单](../../config/t510/current_release.json)描述。

完整单音资格计划186阶段／3122秒正式录制，尚未启动。最终完成仍需两种采样率自动资格、独立复读和Hub人工签核。标准流程见[控制合同](../../docs/science_control.md)，源细节见[寄存器合同](../../docs/science_source_registers.md)。

软件部署／固定闭环[完整队列](../../build/science-software-20261111T081918Z/state.json)终态SOFTWARE_BRIDGE_PASS_PENDING_FIRMWARE，7/7自动通过：三次独立校准、基线、CH1 +90°／+1ns／归零均已真实采集及复读。[结果摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)：相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。范围仅320／220MHz固定接口与符号，不等于连续跟踪或core39资格；人工签核pending。

core39[完整GUI链](../../build/science-tone-verified-20261111T103200Z/state.txt)终态FAILED于布局后CLB门禁：46,257／53,160（87.0%），超过85%预算；布局估算WNS −0.639ns，未布线。此前34项科学门禁、13项数字RTL、两组真实XFFT／官方模型（131,072复数值零差异）和整机综合均PASS。[失败报告及检查点](../../build/science-tone-verified-20261111T103200Z/review-snapshot/manifest.json)已独立保留。

当前候选将抗混叠滤波的四级加法树指定DSP，寄存模型量化／粗延迟判断，并简化细延迟提取；保持数值、延迟窗口、吞吐及时序约束。[针对数值检查PASS](../../build/science-placed-fix-20261111/result.json)。局部综合实测LUT 830／FF 1836／DSP 109（52预加乘法、56 ALU、1查表），比优化前2718／3740明显下降；不能据此宣称整机CLB或时序通过。

[上一GUI队列](../../build/science-tone-verified-20261111T132940Z/state.txt)已FAILED于检查脚本漏计4个PREG=0的ALU，未进入整机综合；已修正分类条件。修正脚本经原GUI对同一真实检查点[复核PASS](../../build/science-dsp-classification-20261111T145000Z/result.json)，41项门禁测试通过；RTL／检查点SHA已核对，未改RTL及85%CLB／最终时序门槛。[新完整GUI链](../../build/science-tone-verified-20261111T145450Z/state.txt)已确认健康启动（armed=1，memory_synth Running synth_design）；资源映射→数字／官方模型→综合→实现→bitstream、失败即停；[GUI确认](../../build/science-tone-verified-20261111T145450Z/healthy-handoff.json)后按规则停止轮询并交还控制。整机物理资源、新bitstream及连续跟踪实机资格pending，不发布。

Board Agent候选补齐取消的F／DAC双时钟确认、CANCELLED回读及owner释放；未确认保留UNKNOWN，旧请求重放不影响后续观测。导出入口拒绝候选与发布身份不一致；未改core38发布清单。[87项针对检查PASS](../../build/science-fengine-agent-review-20261111/result.json)。这些新增修复尚未部署，随新固件资格流程交付。

当前已修复：终态遗留期望收敛、明确保持时钟模板／入口、X未prepare空闲STOP；对应针对测试及实际恢复通过。原[失败现场](../../build/science-software-20261111T080205Z/state.json)、[时钟读数](../../build/science-software-20261111T080205Z/clock-after-configure-failure.json)和[停流静音](../../build/science-software-20261111T080205Z/failure-stop-mute-final.json)保留；无回退，未发布core39。
