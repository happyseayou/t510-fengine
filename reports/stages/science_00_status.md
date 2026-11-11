# 单音科学模拟与连续跟踪：当前状态

2026-11-11：按已确认计划收敛为八路连续单音，宽带资格pending。三仓库旧候选已保存：F dd3abe7、Hub 8aadc47、X 6208f8f；11-10布线失败现场保留。

已完成候选修改：移除DAC宽带FIR／源环形缓存／分数延迟插值及旧ROM；增加180/220/240MHz、25%幅度的专用插值单音源、PRBS15校时及非科学有效性保护；F完整粗细补偿、连续CORDIC和v5保留。Hub及X接口、频点身份、界面和资格队列同步收敛。

冻结完整离线门禁34/34 PASS：三组件Python／Rust／网页、接收机、RTL数值／时序侧带／校时有效性及完整单音源检查均通过，[证据](../../build/science-software-20261111T072910Z/offline/queue-state.json)。源严格单路相位界0.0211°，默认总基线预算0.0564°；这些不替代整机时序或实机资格。

部署：三端current软件已安装，Hub镜像／SPARK编译通过，数据库及原控制程序已备份；GPU整数零差异，离线吞吐3.37×实时。队列在固定闭环首次占用服务时失败，按规则停新组件；本次已启动current Hub／Agent用于对账，X保持停止，无回退。板端仍为已发布core38。待固定闭环通过后提交GUI完整构建及新固件160/320资格。候选[身份](../../config/t510/current_build.json)，发布由[清单](../../config/t510/current_release.json)描述。

完整单音资格计划186阶段／3122秒正式录制，尚未启动。最终完成仍需两种采样率自动资格、独立复读和Hub人工签核。标准流程见[控制合同](../../docs/science_control.md)，源细节见[寄存器合同](../../docs/science_source_registers.md)。

软件队列[终态](../../build/science-software-20261111T074003Z/state.json)FAILED：旧Hub接收机记录无实例、实际FAILED，但期望仍RUNNING，控制权保护拒绝移交。已修复终态无实例STOP的期望收敛，并将显式Hub接口对账纳入完整队列；针对性5项及真实数据库临时表7种状态[检查PASS](../../build/science-software-20261111T074003Z/handoff-sql-check.log)，活动／PID／实例／控制权保护保留。固定阶跃与新固件资格尚未通过。
