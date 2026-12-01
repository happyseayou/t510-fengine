# 连续跟踪补模失败调研

核查时间：2026-11-22 16:32（北京时间）。范围为原观测`3b285ecd-9e1a-463d-a59d-053e20f5732d`及受限的仅读性能试验。生产服务、固件、配置、源和模型未修改，没有重新启动观测。原失败数据和事务记录只读保留。

结论：控制链存在可复现的高延迟与不足的调度余量。板端每次请求都启动新的Python进程、导入PYNQ并重建控制对象；Hub把完整状态回读、审计收尾和补模放在同一个观测锁中。正常整批补模约10秒，而最后一次开始时仅剩约6.72秒有效模型，按现有代码只给约4秒执行预算，不能可靠完成。额外停顿的具体IO点没有分段日志，不能把它全部归因于数据库、网络或某个驱动调用。

**可复算时间线（北京时间11月22日）**

| 时间／阶段 | 原始证据与含义 |
|---|---|
| 03:18:37.437 | 上一批9249～9264完成，F回执errors=0。 |
| 03:18:47.193 | 队列快照remaining=35.2916608秒，大于32秒触发阈值；本轮执行普通read。 |
| 03:18:54.026 | read的science_operations完成时间；距快照6.832秒。 |
| 03:19:05.601 | 该read审计行创建；距操作完成又11.575秒，观测锁覆盖此收尾路径。 |
| 03:19:06.030 | 队列状态查询完成；后续维护再次做完整板端状态回读。 |
| 03:19:15.766 | 最后一批补模事务开始；较旧快照晚28.572秒，按同一Hub时间戳反算只剩6.719秒。 |
| 03:19:16.917 | 9265～9280的不可变批次写入数据库；最终停在X_APPROVED，F回执为空。 |
| 约03:19:19.76 | 读状态再次能取得锁；与floor(6.719)-2=4秒的外层取消预算一致。 |
| 03:19:27～30 | X以连续3秒没有新完整频谱封存失败，队列发出受控STOP。 |
| 03:19:42.766 | STOP完成；Hub STOPPED、F停流、X idle、writer退出。 |

F最后批准队列尾为sample0 `5928960000000` 加origin；精确绝对尾界为6193064553492。最后收到谱起点6193064500244，仅差53248 raw tick（13个4096点谱帧），与队列到期／窗口处理末尾一致。没有保存到期瞬间的硬件expired截图，因此这里保留推断性质。没有F事务日志不能证明HTTP未抵达Agent：Python初始化发生在事务日志写入之前。

**复现的耗时**

| 检查 | 实测 |
|---|---:|
| 生产GET capabilities | 0.013秒 |
| 生产GET tracking/status，两次 | 8.432、8.432秒 |
| 生产GET science/status，两次 | 9.489、9.497秒 |
| 长录制窗口571次成功补模，中位数／P95／最大 | 10.039／10.464／15.260秒 |
| 当前Hub GET观测详情，约3.08 MB | 0.221秒 |
| 当前Hub GET live，约1.13 MB | 0.279秒 |
| 同进程复用已连接控制对象的队列仅读，三次 | 0.138、0.133、0.135秒 |

cProfile的单次追踪状态总耗时9.587秒，其中包导入累计约6.434秒，controller.connect累计约2.727秒；累计值包含嵌套调用，不能相加成独立成本，且cProfile会引入开销。源码确认：

- [Board Agent逐请求spawn Python](/home/astrolab/demo-ant/rust/t510_board_agent/src/lib.rs:504)。
- [helper每次创建FEngineController并connect](/home/astrolab/demo-ant/python/t510_hw.py:903)。
- [connect创建新的T510FEngine](/home/astrolab/demo-ant/python/t510_control.py:343)，其构造会创建PYNQ Overlay及RFDC绑定。
- [维护持锁并读取完整硬件状态](/home/astrolab/Center-HUB/crates/center-hub/src/science.rs:1935)。5秒interval不能保证5秒完成一次检查，因为一次完整状态回读已约9.5秒。
- [补模阈值和外层timeout](/home/astrolab/Center-HUB/crates/center-hub/src/science.rs:1974)依赖剩余时间，但未先保证该时间足够执行完整链路。
- [普通read写操作结果后仍在锁内追加审计](/home/astrolab/Center-HUB/crates/center-hub/src/science.rs:1481)。

仅读原型只在一个临时进程内复用Python模块和控制对象，继续逐次核对实际bitstream SHA1与core ID；每次仍读取真实寄存器和事务文件。禁止download，运行前后journal的state／owner／last_operation／plan_tag一致。它证明初始化开销可以消除；没有试装新模型，不能把0.135秒当成整批补模或生产性能验收。原型进程已退出，服务仍使用原实现。

数据库EXPLAIN的四个只读查询执行时间为0.072、0.180、0.546、6.168 ms；普通EXPLAIN不含全部传输／反序列化开销，所以同时测了实际Hub GET。它们不能排除故障当刻的短时IO等待。Hub／Postgres容器无重启或OOM记录。正式窗口接收缺包、缺谱、内核丢包／耗尽、解析、ring、重复及GPU计数增量均为0；最后X批准了9280段，未触及16384段上限。这些证据不支持直接把问题归因于相关计算溢出、缺包、磁盘满或计划容量拒绝。

**建议的最小修复范围：Board Agent与Hub控制软件**

1. Board Agent监督一个专用于science读写的常驻Python worker，复用模块和已连接对象，沿用现有校验及装载逻辑。硬件寄存器与事务日志保持权威；保留owner／generation／operation、144-word CRC、八路原子模型、未知结果对账及current-only。配置／bitstream身份变化、Agent／worker重启时先使缓存失效并核对硬件，不能重放未知写请求。全量配置仍走独占流程，缓存失效和重新预热在正式开流前完成。
2. Hub补模巡检使用轻量队列快照，完整RFDC／LMK回读及审计不阻塞补模调度。保持单一写控制者及STOP优先，模型在进入装载临界区前预编译。5秒巡检、32段缓存、2秒段与16段追加合同先保留，以实际队列空槽和有效期重新核对可用预算；若需提前触发则显式修订调度合同，不能盲目多装导致队列溢出。
3. 每阶段记录单调时钟耗时：排队、取快照、编译、X批准、F请求、F校验、持久化、审计。用快照时间加剩余数据时间形成绝对截止时刻，在每一步扣除已耗时间；剩余预算小于测得的安全装载预算时不得继续假定能够成功。
4. 超时取消必须落一条独立持久化的OUTCOME_UNKNOWN／故障事件，保留首个原因和最后完成阶段，再按硬件及operation ID对账。当前timeout会drop整个perform_locked future，使其正常错误分支不能执行，留下STARTED／X_APPROVED；后续record_status和STOP又覆盖last_result，故障细节不足。不能简单把200秒HTTP超时加长到超过硬件有效期。

X的相关数学、500 ms科学记录和F的现有延迟／相位数值合同保持。X可补充批准请求的收发单调时间，但本次没有证据需要先重构GPU或修改RTL。500 ms是科学积分落盘周期，与2秒模型段及补模时限分别处理。

**修复后的最小验证**

先完成控制软件的确定性延迟／断连／worker重启／未知写结果检查及大历史负载（约14432段），再做短实机连续补模，测量真实读写延迟和端到端余量。快照目标≤0.5秒、预编译后的整批装载目标≤2秒仅作为候选设计预算，须以真实CRC装载测量确认。覆盖一次5～15秒普通监控／审计延迟注入，确认它不推迟补模；超出模型覆盖能力时仍必须撤销有效性并停流。短门禁通过后才发新的完整8小时队列，保留原失败数据，不放宽幅相和完整性门限。

**证据与外部说明**

全部原始时间线、查询计划、仅读HTTP延迟、cProfile和缓存原型结果见[机器可读结论](/home/astrolab/demo-ant/build/refill-control-research-20261122T081635Z/findings.json)及同目录文件。原失败核查见[8小时终态](/home/astrolab/demo-ant/build/science-eight-hour-audit-20261122T062739Z/summary.json)。本仓库Cargo锁定Tokio 1.52.4，本地依赖源码确认timeout取消行为；[Tokio timeout说明](https://docs.rs/tokio/latest/tokio/time/fn.timeout.html)和[1.52.4 Mutex说明](https://docs.rs/tokio/1.52.4/tokio/sync/struct.Mutex.html)支持取消／FIFO语义，[PostgreSQL 17 EXPLAIN说明](https://www.postgresql.org/docs/17/sql-explain.html)说明只读查询计时的边界。
