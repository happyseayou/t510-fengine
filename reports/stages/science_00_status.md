# 单音科学模拟与连续跟踪：当前状态

2026-11-11：按已确认计划收敛为八路连续单音，宽带资格pending。三仓库旧候选已保存：F dd3abe7、Hub 8aadc47、X 6208f8f；11-10布线失败现场保留。

已完成候选修改：移除DAC宽带FIR／源环形缓存／分数延迟插值及旧ROM；增加180/220/240MHz、25%幅度的专用插值单音源、PRBS15校时及非科学有效性保护；F完整粗细补偿、连续CORDIC和v5保留。Hub及X接口、频点身份、界面和资格队列同步收敛。

冻结完整离线门禁34/34 PASS：三组件Python／Rust／网页、接收机、RTL数值／时序侧带／校时有效性及完整单音源检查均通过，[证据](../../build/science-software-20261111T072129Z/offline/queue-state.json)。源严格单路相位界0.0211°，默认总基线预算0.0564°；这些不替代整机时序或实机资格。

待办：先执行完整软件部署／core38固定闭环队列，再提交GUI完整构建链；Hub SSH访问已恢复，新固件160/320实机资格未执行。SPARK旧current仍运行，未移交接收器；板端仍为已发布core38，未重标或回退。当前候选[身份](../../config/t510/current_build.json)，真实发布仍由[清单](../../config/t510/current_release.json)描述。

完整单音资格计划186阶段／3122秒正式录制，尚未启动。最终完成仍需两种采样率自动资格、独立复读和Hub人工签核。标准流程见[控制合同](../../docs/science_control.md)，源细节见[寄存器合同](../../docs/science_source_registers.md)。

软件队列[终态](../../build/science-software-20261111T072129Z/state.json)FAILED于Hub默认构建器导出时缺失快照，未部署／移交服务；恢复检查时现有Hub健康。打包和安装统一改用独立current构建器，新镜像层生成与载入[检查PASS](../../build/science-builder-20261111T072737Z/preflight.log)，原缓存与失败证据保留。待重提完整离线→构建→备份／部署→core38固定闭环队列；该队列不发布core39，部署／闭环尚未判定通过。
