# current单音科学控制合同

候选core`0x00010039`、SPEC v5/192-byte头、8192-byte IQ16载荷、16块；发布清单只描述实际已发布core38，禁止将旧bitstream重标成新身份。固定core38只用于Hub固定闭环过渡，之后仅维护current。

本轮：单FPGA／单SPARK／八路DAC→ADC，160/320MS/s，100米虚拟阵列，自然速度，220MHz主测、180/240MHz分次验证，RF中心200MHz、幅度25%、增益1、ADC DSA 6 dB（2026-11-21用户确认的新单音工作点）。共同宽带及真实天线资格pending。

Hub是唯一写控制者，网页／MCP共用观测、owner generation及operation身份；X受管只读，不自行启停F。请求、排队、硬件生效、SPEC/GPU实际采用、科学合格分别显示。未知写结果先回读对账。

连续补偿仍为32×2秒模型段，初始64秒，Hub每5秒检查，剩余≤32秒时追加16段；补充受数据时间截止期约束。F每谱帧按320MHz sample0推进，160/320分别8192/4096 raw ticks。源和F时间用实际映射关联；UTC展示，TAI锚定模型。模型耗尽或时间失效由硬件先撤销VALID再停止，不依赖Hub在线。

Board Agent沿用`/api/v2/correction`及`/api/v2/tracking/{load,commit,status,cancel}`。`/api/v2/source`只接受tone、中心200MHz、频点180/220/240MHz、amplitude_percent=25、接线wiring_id和expected_source_epoch；宽带／种子／旧RMS配置明确拒绝。寄存器和数值见[源合同](science_source_registers.md)。

取消回读明确显示`CANCELLED`；确认F／DAC两个执行时钟域均停止模型、F停止输出后才释放观测owner。取消未确认则保留owner和UNKNOWN事务，禁止新观测写入。旧operation重放只返回原结果，不会取消后续观测。

Board Agent的`science.json`仅保存事务状态和操作索引。已完成操作的完整请求／结果先写入同目录`science.json.records/<SHA256>.json`并同步，再原子发布引用；重放核验长度、SHA和事务身份后返回原结果。未知事务仍保留且不重发；旧内联记录只在下一次受锁写入时迁移，不删除历史证据。归档／备份必须同时保留索引与该目录，不能单独复制索引。

`/api/v2/diagnostics/timing/marker`开启／关闭非科学校时标记；随后经`timing`抓取、`timing/qualify`资格、关闭标记，再预约模型。所有写携带owner_id／owner_generation／observation_id／operation_id／expected_board_id；marker操作还检查expected_source_epoch。64位字段用十进制字符串。

校时不依赖宽带源：PRBS15相位编码单音＋两次独立CH0抓取。映射绑定固件SHA、启动身份、RFDC／采样率／IQ／频率／接线与波形身份，配置变化重新资格。仪器校准另做三个独立零几何epoch，换频点不能转移校准。

X保留全部36项×4096bin整数相关、真实有效时间区间、100ms分段及同源计划内1s合并；显示CH1相对CH0，文件V01符号相反。录制保存全部科学产品、设置／回读／事件及manifest。校时和过渡排除，科学数据不静默丢弃。

统一离线门禁为`scripts/t510_science_gate.py`，源短门禁为`scripts/t510_science_source_check.py`；完整GUI队列自动接续数字、真实XFFT／官方模型、综合、实现及bitstream。布局阶段保存完整层级／拥塞／时序报告并确认无宽带源实例，CLB推进预算85%；最终以合法路由和原时序门禁为准。

完整资格队列由Hub仓库`scripts/qualify_science.py`提供，--plan不访问硬件；186阶段、3122秒正式录制，包含160/320、三个频点、连续负对照、900秒及硬件模型到期故障。健康启动后交还控制；失败保留，无自动回退。人工复现和独立复读后才完成本轮。

固定manual阶跃按同源epoch内显式取得的两秒原始基线评价相位/功率变化，独立仪器校准绝对残差同时保存；正确跟踪和负对照继续按独立校准验收。若仅修复X证据/复核程序，可用`scripts/t510_science_hardware_queue.py --resume-science-from <原FAIL目录> --submit --output <新目录> --config <原requested-config.json>`：核对原任务已退出及bit/TCXO证据一致，由Hub维护交接，更新X和复核程序，再从头执行全部186项；不重发固件，不补判旧FAIL，不自动降低门限。

新固件上板的统一入口为`scripts/t510_science_hardware_queue.py --submit --output <新证据目录> --config <资格配置>`；`--plan`无硬件操作，`--status`读取原任务。完整链依次部署Hub维护控制、由Hub占用板卡和SPARK并静音DAC／停止X、更新current接收机、执行板载TCXO discovery40／fixed40及五种模式60秒标准资格，再停止临时TIME接收机并由Hub恢复managed X，自动进入完整单音科学队列。标准资格执行器在Hub保留资源占用期间接管硬件；不同时运行两份接收器。失败保留占用和现场，不自动切回旧组件。外部参考及人工签核仍独立pending。

Hub的`maintenance_begin`／`maintenance_end`使用既有science observation actions及operation_id日志；维护中拒绝观测写操作。结束维护前必须确认新core身份、停流／静音、TIME接收服务inactive，以及managed X为idle且未prepare。科学工作区使用current/v2实读；旧采集器页的core32 discovery合同不用于新资格，也不应用其历史配置。

维护失败恢复只对日志证明的`maintenance_begin`参数校验拒绝开放：统一队列可加`--resume-maintenance-from <原失败目录>`，保留原Hub占用、原观测编号及原证据，先检查原进程已退出、配置一致和两份接收服务停止，再由Hub执行只读硬件对账及`maintenance_reconcile`状态修复。未知写结果或其他失败拒绝此入口。新的维护请求使用新operation_id；DAC硬件0–360°回读先转换为写接口的−180–180°，相位字保持一致。任何恢复检查失败仍停止，不自动启动X或旧接收器。

若MTS两组40次均通过而Agent安装失败，可使用`--resume-tcxo-from <失败目录>`：核对原任务退出、匹配固件SHA／core／参考与固定目标的MTS证据、保留的Hub维护占用，以及MMIO实读core39停流／DAC静音。恢复完整剩余队列，复用通过的MTS，继续五种模式60秒及科学队列。空间不足时仅备份并逐文件校验可再生成的APT元数据缓存后清理，不改实验数据与历史日志；标准资格已把板端空间检查前置，安装器保留512MiB门限并明确报告原因。

已完成current Agent安装、失败于模式矩阵的任务使用`--resume-matrix-from <原目录>`，先核对原队列终态、原Hub占用、停流静音及core39零错误，再复用匹配的MTS证据重新执行完整五模式及科学队列。磁盘缓存可能被APT daily再生成，恢复前重新检查。NIC资格先用ethtool刷新硬件，再取netdev基线，NIC窗口包围应用窗口；保存刷新前／后原值及时间，不清零或扣除drop，计数缺失／重置同样失败。

软件迁移与core38固定闭环通过`scripts/t510_science_software_queue.py`作为完整失败即停任务提交；该队列可按标准CONFIGURE重新装载同一已发布core38，不发布core39。`/api/v2/science/status`在一个独占helper中获取状态／补偿／模型／源，Hub维护周期内部复用本次硬件快照。

单音启动先由Hub在停流、X未prepare时执行`signal_condition`，写入八路DSA 6 dB及TIME/SPEC增益1并回读；配置身份进入模型metadata与硬件gain SHA。完整CONFIGURE仍恢复硬件默认DSA0，不能跳过该步骤。两次八路纯单音抓取及官方FFT数值余量检查通过后才进入完整科学资格；历史DSA0结果不作为新工作点校准。

短验证使用通用入口`qualify_science.py --profile tone_quick`：220 MHz，320/160两种采样率，各三次独立零几何校准；320同一源epoch内关闭→正确→错误→正确跟踪与一次模型到期检查，160连续60秒回归。共12项、268秒计划录制；相位／功率／相干／完整性门限及独立复读沿用完整资格。结果单独标记`quick_validation_pass`，不宣称186项完整资格或900秒稳定性通过；此前实验保留，不重用跨源epoch基线。只有在用户明确要求缩减或停止时，才有序停止原队列、确认F停流及X排空，再用新目录提交短队列。

校时映射复用的计数连续性采用`T510_SOURCE_CLOCK_ANCHOR_V1`：每次DAC计数快照配对本机单调时间的调用前后边界，校时计算和硬件身份回读在配对区间之外完成。单次采集跨度不超过100 ms；连续性原有100 ms／100 ppm余量保持，保存实际配对区间及比较证据。缺少成对锚点的旧映射需重新校时，不能把旧计数和稍后电脑时间拼接比较；真实计数复位、异常速率及不确定采集继续拒绝。

## 受监督的science worker

Agent对science读写复用单个Python进程及已连接控制对象，逐次核对活动bitstream和core ID；硬件寄存器与事务文件仍为权威。配置和其他独占写操作会先终止worker、清除驱动缓存。空闲worker意外退出可在下一次新请求前重新创建；在途请求被取消、协议错位或超时均返回未知结果，不重发该请求，也不走旧路径回退。首次冷启动预热预算为至少30秒；正式开流前完成预热，运行中的物理模型截止时刻仍由Hub和硬件独立限制。

`GET /api/v2/tracking/worker`仅读取进程诊断。`tracking/status`用于轻量队列巡检，完整RFDC/LMK状态仍由`science/status`提供。普通API、owner/generation/operation、144-word CRC和固定补偿合同不变；CONFIGURE后重建缓存。
