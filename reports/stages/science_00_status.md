# 单音科学模拟与连续跟踪：当前状态

2026-11-12：按已确认计划收敛为八路连续单音，宽带资格pending。三仓库旧候选已保存：F dd3abe7、Hub 8aadc47、X 6208f8f；11-10布线失败现场保留。

已完成候选修改：移除DAC宽带FIR／源环形缓存／分数延迟插值及旧ROM；增加180/220/240MHz、25%幅度的专用插值单音源、PRBS15校时及非科学有效性保护；F完整粗细补偿、连续CORDIC和v5保留。Hub及X接口、频点身份、界面和资格队列同步收敛。

软件交接基线的完整离线门禁34/34 PASS：三组件Python／Rust／网页、接收机、RTL数值／侧带／校时有效性及单音源检查通过，[证据](../../build/science-software-20261111T081918Z/offline/queue-state.json)。源严格单路相位界0.0211°，默认总基线预算0.0564°；最新插值位宽修改的完整门禁由新GUI链重跑，不能替代整机时序或实机资格。

部署：三端current软件安装、Hub镜像／SPARK编译、显式遗留占用对账与Hub启动受管X均通过；数据库和原程序已备份。GPU整数零差异、离线吞吐达到≥1.2×实时门槛。板端仍为已发布core38；core39已完成合法布线，但setup时序未过（WNS −0.247ns），正在修复，160/320新科学资格未执行。候选[身份](../../config/t510/current_build.json)，发布由[清单](../../config/t510/current_release.json)描述。

完整单音资格计划186阶段／3122秒正式录制，尚未启动。最终完成仍需两种采样率自动资格、独立复读和Hub人工签核。标准流程见[控制合同](../../docs/science_control.md)，源细节见[寄存器合同](../../docs/science_source_registers.md)。

软件部署／固定闭环[完整队列](../../build/science-software-20261111T081918Z/state.json)终态SOFTWARE_BRIDGE_PASS_PENDING_FIRMWARE，7/7自动通过：三次独立校准、基线、CH1 +90°／+1ns／归零均已真实采集及复读。[结果摘要](../../build/science-software-20261111T081918Z/fixed-bridge-summary.json)：相位误差≤0.428°、功率变化≤0.099dB、SNR≥51.98dB、相干幅度≥0.999992、稳定有效比例100%。范围仅320／220MHz固定接口与符号，不等于连续跟踪或core39资格；人工签核pending。

core39最新[完整GUI链](../../build/science-tone-verified-20261111T145450Z/state.txt)终态FAILED于bitstream前时序门禁。整机CLB 44,309／53,160（83.35%）已通过85%预算，合法布线／路由错误0；最终WNS −0.247ns、TNS −140.517ns、setup失败1967端点，WHS +0.004ns、hold失败0。34项科学门禁、13项数字RTL及两组真实XFFT／官方模型通过。新bitstream未生成、未发布；[失败报告及检查点](../../build/science-tone-verified-20261111T145450Z/review-snapshot/manifest.json)已独立保留。

当前候选针对系数写总线、模型队列BRAM及旋转器BRAM→选择逻辑增加本地寄存／流水：数据、bin、模型与时间侧带同步延后，吞吐、样本时间和时序门槛保持。[短检查PASS](../../build/science-timing-20261112T042000Z/unit/result.json)：旋转数值／饱和／侧带／生效时间、两套时钟全部模型字段复制、续段／复位、DAC控制及Vivado严格编译。仍需完整PFB／真实FFT回归及新的整机实现验证；[失败端点诊断](../../build/science-timing-20261112T042000Z/state.txt)正在原GUI提取，新完整构建待提交。连续跟踪实机资格pending。

Board Agent候选补齐取消的F／DAC双时钟确认、CANCELLED回读及owner释放；未确认保留UNKNOWN，旧请求重放不影响后续观测。导出入口拒绝候选与发布身份不一致；未改core38发布清单。[87项针对检查PASS](../../build/science-fengine-agent-review-20261111/result.json)。这些新增修复尚未部署，随新固件资格流程交付。

当前已修复：终态遗留期望收敛、明确保持时钟模板／入口、X未prepare空闲STOP；对应针对测试及实际恢复通过。原[失败现场](../../build/science-software-20261111T080205Z/state.json)、[时钟读数](../../build/science-software-20261111T080205Z/clock-after-configure-failure.json)和[停流静音](../../build/science-software-20261111T080205Z/failure-stop-mute-final.json)保留；无回退，未发布core39。
