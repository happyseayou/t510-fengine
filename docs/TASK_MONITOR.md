# 任务状态页

实验室开发机：**http://192.168.100.192:8090/**。

页面每3秒读取已登记任务，展示当前步骤、验证项目数、逐步结果、失败原因及最近日志。
没有任务运行时明确显示“当前没有运行中的任务”。任务进程必须与提交时的启动身份一致；
进程退出且没有终态记录时显示异常，不能把旧PID或旧进度当作仍在运行。
网页断连时撤销实时状态、保留上次记录并重连。步骤比例不用于推算剩余时间。

这是只读开发任务页，与Hub观测控制台、X科学数据面板分开。它不连接Vivado MCP、
不查询或接管GUI、不启动／停止／重试任务。常驻服务只读取登记的状态文件和进程身份，
不改变长任务健康启动后交还控制、等待用户通知再检查终态的规则。

## 服务

用户systemd服务`t510-task-monitor.service`，入口`/usr/bin/python3 scripts/t510_task_monitor.py serve`。
安装文件见`deploy/t510/t510-task-monitor.service`，监听8090端口；只提供GET读取，写请求返回405。
服务失败重启仅重启网页服务，不重启任何实验任务。

```bash
systemctl --user status t510-task-monitor.service
curl http://127.0.0.1:8090/api/tasks
```

## 新任务登记

`t510_independent_rtl_check.py`已自动登记完整计划、提交进程身份，并原子更新进度和终态。
后续同入口提交的新RTL队列会自动出现在页面。任意新队列在提交时使用同一通用合同登记：

```python
from python.t510_task_status import register, atomic_json
register(root, evidence_directory, title, kind, plan, scope, pid=worker_pid)
atomic_json(evidence_directory / 'progress.json', {
    'state': 'RUNNING', 'step': step_id,
    'completed_steps': [{'name': previous_step_id, 'returncode': 0}],
})
# 最终步骤结束或首次失败后，写一次真实终态，不启动另一任务接管。
atomic_json(evidence_directory / 'result.json', {
    'status': 'PASS', 'steps': actual_completed_steps,
})
```

`plan`是顺序数组，每项包含`id`、`label`、`role`；验证项使用`role: test`。
只有全部计划步骤存在且返回码为零时，终态PASS才可显示通过。仿真运行器仍须验证实际
完成标志，不能仅凭进程返回0。FAIL可附`error`及`failed_step`，后续步骤显示未执行。
固件生成后需复核时使用`BUILT_PENDING_REVIEW`，不标为正式资格通过。
其他构建／资格入口需在提交时接入此合同，不会自动扫描旧目录或凭进程名称猜测结果。

注册目录必须位于本仓库`build/`内；同一任务ID不可改绑。登记表为
`build/task-monitor/registry.json`，目录内`task.json`为展示计划。
仅允许读取登记步骤对应的`.log`、队列日志和明确选择的result／progress／review JSON。
不提供任意路径浏览，不暴露未登记配置文件；日志尾部限制为64 KiB。

## 验证

FPGA构建的`iteration`范围保留完整数据通路、全部32768个PFB系数的实际入口写入、
数量／CRC／AXI提交回读、真实XFFT及官方数值模型。顶层使用`PFB_STREAM_LOAD`，
避免反复进行逐字主机总线装载；`qualification`仍要求完整逐字AXI装载，拒绝用stream证明替代。
顶层在装载前先检查时间绑定、全部512位v6输出连接、粗延迟和输入CDC，并对每段设置仿真期限。
身份注入探针只证明字段连线；诊断强制零FIR及跳过装载的记录不能用作数值或实机资格证明。

仅修改构建编排或物理面积策略时，可由完整构建入口传入`--reuse-verified`对应的既有
完整验证目录。先逐项复核源码哈希、22项数字门禁、独立RTL完整计划／完成标志、科学源
结果及日志、真实IP日志和数据文件SHA，再在新证据目录重新执行官方位精确模型比较。
RTL、测试台、XDC、科学模型、协议或IP变化均拒绝复用；构建编排允许项固定列在检查器中。
新结果记录`reused_validation`及原始证据路径，不把复核称为重新仿真；综合、实现和bitstream
仍通过原GUI完整重建，不复用旧物理结果。

综合后的系数RAM、FIFO及源保护／载波网表检查由GUI提交的`synth_1`后置钩子执行。
主GUI只核对本轮完整回执及产物，再自动进入实现，避免打开大网表触发I/O约束界面崩溃。
回执缺失、陈旧或任一检查失败均停止，不跳过检查继续构建。

整机综合网表的系数RAM、FIFO RAM、源保护与载频相位检查在GUI启动的综合run的POST hook
内完成，任一失败即停止。GUI控制器只核对本轮新鲜、完整的回执并收集证据，再自动启动实现；
不为检查另行打开综合网表，避免I/O约束视图加载大网表时崩溃。旧回执、缺项或综合进程异常退出
均不能进入实现。

迭代构建完成并通过最终报告复核后，使用`scripts/t510_numeric_qualification.py --build <原GUI证据目录> --output <新资格目录>`
登记独立的发布前队列。先在原GUI执行标准导出并将`export-state.txt`写为RUNNING／PASS／FAIL；
该队列只读取回执，校验固件SHA及身份，然后自动运行正式逐字AXI数字门禁、三仓软件与RTL、
两组真实XFFT及官方模型。成功不重复综合／实现，不自动上板；硬件及人工资格保持pending。
源文件提交后冻结，失败即停并保留现场，不能将iteration证明当作正式资格或沿用旧固件的MTS结果。

数值资格通过后，`scripts/t510_current_hardware_handoff.py --proof <数值资格目录> --observation <Hub旧测试编号> --output <新交接目录>`
登记完整硬件交接队列：候选包及SPARK GPU检查→缓存去重／必要的APT转存→Hub维护→
接收端先行→板载TCXO标准资格→临时接收机停用→受管X恢复→维护结束及回读封存。
该队列不调用旧的联合源模型科学流程，不宣称独立科学跟踪或新版Hub页面验收完成；
外参考保持pending。任何正在录制或已进入有效科学观测的状态均拒绝移交。

维护中的MTS在安装前失败时，可用同一入口的`--resume-from <原失败目录>`恢复完整剩余流程。
必须先确认原进程终止、原Hub维护租约保留、两接收器及板端守护进程inactive，直接实读同一固件且停流／静音；
不启动旧服务、不重试未知写。`--identity-review`只接收绑定原数值证明、算法比较、回归日志及当前源码SHA的身份修复证据。
Python current身份统一在`t510_core_contract.py`，发布包在隔离解释器中核验控制器、看门狗、尺度、增益、固定补偿及SPEC长度，先于任何硬件下载。

```bash
build/test-venv/bin/python -m pytest -q tests/test_t510_task_status.py tests/test_t510_independent_rtl_check.py
python3 scripts/t510_task_monitor_ui_check.py --url http://127.0.0.1:8090/ --output <新的证据目录>
```

浏览器检查使用独立无头Chromium；运行态、日志切换、失败和断连在临时端口隔离服务上模拟，
不修改真实任务证据。桌面及手机截图、检查结果保存到指定证据目录。

完整硬件交接通过后，`scripts/t510_console_delivery.py --previous <已通过的交接目录> --output <新交付目录>`
登记两块式Hub控制台的完整失败即停队列。它先检查隔离数据库、模拟设备生命周期、科学显示与浏览器，
再构建候选，在Hub维护租约内备份数据库并更新current Hub／Processor Agent／X／Board软件。
不调用Vivado、不下载固件、不启动旧接收机。末尾在160／320实测外部接收与独立单音、源校时、
接收重启保持源身份、模型补充及500 ms记录／整数复读；完成后停流关源，保存人工操作草稿。
短时生命周期通过不代表完整相位资格或人工验收。任何未知写结果只查询原操作；失败保留现场，
不重放请求或自动回退。源码冻结后不边跑边改；Hub迁移前保留数据库备份与历史操作。

若三端已发布，首轮160 MS/s遇到已识别的Hub增益请求错误或X在线入口误拒绝SPEC v6，
可加 `--resume-live <失败交付目录>`提交接续。预检核对原操作与停止回执、F／X实际静止、
模型队列清空、资源释放和候选源码范围。队列发布对应组件后，以新的会话完成两种采样率联测。

Hub发布后网页ready不代表Processor Agent已经重连，维护修复队列先等待Agent在线，再发一次带操作编号的停止请求。空闲X不重写历史控制权；正式交接对Hub停止流程的局部变更执行逆向源码SHA比较及回归，其他科学／数值变化不能沿用原证明。

控制连接恢复使用`scripts/t510_control_resilience_queue.py`：离线故障注入→current软件构建与受控交接／数据库备份→120秒实机录制内暂停控制代理12秒→整数复读与单文件封存；加`--eight-hours`后仅在前述全部通过时接续8小时录制。暂停的恢复由远端systemd任务负责，不依赖SSH；不暂停X数据线程、不下载固件。失败保留现场。控制断联不作为主动停止观测的理由，硬件模型到期仍撤销VALID。

同一控制恢复队列若已完成`ready`而短测在源目标预编译边界失败，可使用`--resume-from <原任务>`。入口先确认原父／子任务终止、完整部署前缀、同一失败会话及受限源码差异，再核验实际已装Board／Processor Agent和Hub源码。仅重建发布Hub并备份数据库；短测、断联与8小时仍完整自动接续，旧结果不改写。其他失败或组件变化拒绝沿用该恢复路径。

因启停／冷启动合同错误终止的队列，可用 `--previous-failure <原队列>`提交新的完整控制恢复队列；先检查原父子进程终态及会话身份，不复用部署步骤。允许受控停止属于原会话、尚未收到数据的prepared X，拒绝接管活动录制。发布后先验证实板冷启动查询被断开仍完成、原操作回执可读，再执行短时控制断联和8小时；与仅重发请求或无限增大超时不同，硬件UNKNOWN结果始终不能盲重试。

`--resume-ready-from <原队列>`仅用于完整部署已成功、就绪检查失败且短录制尚未启动的情形。先验证原进程终止、会话身份、运行软件源码未变及实际安装哈希、Hub仍持有维护权，再续接就绪／短测／8小时。Agent重启后必须等非硬件HTTP就绪，TCP连接拒绝不能计作断连注入成功；已接受请求必须完成，并由下一请求证明常驻进程存活。读取可有限重试，写请求不能借此盲重发。

`--repair-maintenance-from`用于已部署且仍处于Hub维护控制下的就绪失败修复：沿原终态链定位实际安装manifest，确认所有原任务已退出、尚未开始录制、源与接收已停止。只对已审阅的软件改动重新构建／发布Hub和Board Agent，保留固件与X数据路径。后续自动接续就绪、短录制断联及8小时；详见`docs/CONTROL_RECOVERY.md`。
