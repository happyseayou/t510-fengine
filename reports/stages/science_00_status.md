# 单音科学模拟与连续跟踪：当前状态

2026-11-11：按已确认计划收敛为八路连续单音，宽带资格pending。三仓库旧候选已保存：F dd3abe7、Hub 8aadc47、X 6208f8f；11-10布线失败现场保留。

已完成候选修改：移除DAC宽带FIR／源环形缓存／分数延迟插值及旧ROM；增加180/220/240MHz、25%幅度的专用插值单音源、PRBS15校时及非科学有效性保护；F完整粗细补偿、连续CORDIC和v5保留。Hub及X接口、频点身份、界面和资格队列同步收敛。

冻结完整离线门禁34/34 PASS：三组件Python／Rust／网页、接收机、RTL数值／时序侧带／校时有效性及完整单音源检查均通过，[证据](../../build/science-software-20261111T081918Z/offline/queue-state.json)。源严格单路相位界0.0211°，默认总基线预算0.0564°；这些不替代整机时序或实机资格。

部署：三端current软件安装、Hub镜像／SPARK编译、显式遗留占用对账与Hub启动受管X均通过；数据库和原程序已备份。GPU整数零差异、离线吞吐达到≥1.2×实时门槛。板端仍为已发布core38；core39 GUI构建及160/320新科学资格未执行。候选[身份](../../config/t510/current_build.json)，发布由[清单](../../config/t510/current_release.json)描述。

完整单音资格计划186阶段／3122秒正式录制，尚未启动。最终完成仍需两种采样率自动资格、独立复读和Hub人工签核。标准流程见[控制合同](../../docs/science_control.md)，源细节见[寄存器合同](../../docs/science_source_registers.md)。

软件部署／固定闭环[完整队列](../../build/science-software-20261111T081918Z/state.json)终态SOFTWARE_BRIDGE_PASS_PENDING_FIRMWARE，7/7自动通过：三次独立校准、基线、CH1 +90°／+1ns／归零均已真实采集及复读。[结果摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)：相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。范围仅320／220MHz固定接口与符号，不等于连续跟踪或core39资格；人工签核pending。

core39[原GUI队列](../../build/science-tone-verified-20261111T093517Z/state.txt)终态FAILED：前置资源DSP54而非合同53，整机综合／布线尚未启动。GUI检查点确认多出的DSP位于单音插值乘法；已明确19位中间差值，保持流水延迟和数值不变，[两用例15,744复样本零差异](../../build/science-tone-product-width-20261111/results.json)。资源门槛保持URAM0、DSP53／preadd52，待重新提交完整GUI链实测；不得据此前置数值通过发布固件。

当前已修复：终态遗留期望收敛、明确保持时钟模板／入口、X未prepare空闲STOP；对应针对测试及实际恢复通过。原[失败现场](../../build/science-software-20261111T080205Z/state.json)、[时钟读数](../../build/science-software-20261111T080205Z/clock-after-configure-failure.json)和[停流静音](../../build/science-software-20261111T080205Z/failure-stop-mute-final.json)保留；无回退，未发布core39。
