# 单音科学模拟与连续跟踪：当前状态

2026-11-11：按已确认计划收敛为八路连续单音，宽带资格pending。三仓库旧候选已保存：F dd3abe7、Hub 8aadc47、X 6208f8f；11-10布线失败现场保留。

已完成候选修改：移除DAC宽带FIR／源环形缓存／分数延迟插值及旧ROM；增加180/220/240MHz、25%幅度的专用插值单音源、PRBS15校时及非科学有效性保护；F完整粗细补偿、连续CORDIC和v5保留。Hub及X接口、频点身份、界面和资格队列同步收敛。

冻结完整离线门禁PASS：三组件Python／Rust／网页、接收机、RTL数值／时序侧带／校时有效性及完整单音源检查均通过，[证据](../../build/science-software-20261111T065033Z/offline/queue-state.json)。源严格单路相位界0.0211°，默认总基线预算0.0564°；这些不替代整机时序或实机资格。

待办：先执行完整软件部署／core38固定闭环队列，再提交GUI完整构建链；Hub SSH访问已恢复，新固件160/320实机资格未执行。SPARK旧current仍运行，未移交接收器；板端仍为已发布core38，未重标或回退。当前候选[身份](../../config/t510/current_build.json)，真实发布仍由[清单](../../config/t510/current_release.json)描述。

完整单音资格计划186阶段／3122秒正式录制，尚未启动。最终完成仍需两种采样率自动资格、独立复读和Hub人工签核。标准流程见[控制合同](../../docs/science_control.md)，源细节见[寄存器合同](../../docs/science_source_registers.md)。

软件队列[终态](../../build/science-software-20261111T065033Z/state.json)FAILED于Hub镜像并行解包Cargo缓存，尚未部署／移交服务；现有Hub健康。已为API／MCP构建缓存加互斥，部署文件纳入冻结身份，准备重提完整离线→构建→备份／部署→core38固定闭环队列，失败即停、无自动回退。本队列不发布core39。
