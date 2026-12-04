# 任务状态页

实验室开发机：**http://192.168.100.192:8090/**。

页面每3秒读取已登记任务，展示当前步骤、验证项目数、逐步结果、失败原因及最近日志。
没有任务运行时明确显示“当前没有运行中的任务”。任务进程必须与提交时的启动身份一致；
进程退出且没有终态记录时显示异常，不能把旧PID或旧进度当作仍在运行。
网页断连时撤销实时状态、保留上次记录并重连。步骤比例不用于推算剩余时间。

这是只读开发任务页，与Hub观测控制台、X科学数据面板分开。它不连接Vivado MCP、
不查询或接管GUI、不启动／停止／重试任务。常驻服务只读取登记的状态文件和进程身份，
不改变长任务健康启动后交还控制、等待用户通知再检查终态的规则。

`diagnostic` GUI构建单独显示“快速完整性与顶层停流验证”，自动接续完整综合、实现和bitstream。
其范围明确标为未执行真实XFFT、数值/科学/正式发布资格未通过；物理时序、资源及DRC检查不变。
生成结果为`BUILT_PENDING_REVIEW`，不自动导出、发布或上板。

## 服务

用户systemd服务`t510-task-monitor.service`，入口`/usr/bin/python3 scripts/t510_task_monitor.py serve`。
安装文件见`deploy/t510/t510-task-monitor.service`，监听8090端口；只提供GET读取，写请求返回405。
服务失败重启仅重启网页服务，不重启任何实验任务。

```bash
systemctl --user status t510-task-monitor.service
curl http://127.0.0.1:8090/api/tasks
```

## 新任务登记

多板完整性修复的完整离线入口为
`build/test-venv/bin/python scripts/t510_integrity_validation.py --output build/<唯一证据目录>`。
它登记一次完整队列：正式逐字AXI数字RTL（含首错/缺拍/打包/逐样本回归）→三仓软件→独立RTL
→两组真实XFFT及官方位精确模型；失败即停。`--plan`只做预检。该入口不操作板卡、不启动Vivado
构建或接收器，数字PASS不等于硬件同步/相位资格。任务页显示父队列和子验证日志；源文件提交后冻结。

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
嵌套任务如每轮的`quick/`须按完整证据路径生成唯一ID，不能只用末级目录名跨轮复用。
快速检查入口在任务登记、环境准备或源码冻结阶段失败也写入`FAIL`结果及具体阶段；
GUI给出对应`quick/result.json`和`quick-driver.log`入口，原失败目录保留不覆盖。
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

整机综合网表的系数RAM、FIFO RAM、源保护与载频相位检查在GUI启动的综合run的POST hook
内完成，任一失败即停止。GUI控制器只核对本轮新鲜、完整的回执并收集证据，再自动启动实现；
不为检查另行打开综合网表，避免I/O约束视图加载大网表时崩溃。旧回执、缺项或综合进程异常退出
均不能进入实现。

迭代构建完成并通过最终报告复核后，使用`scripts/t510_numeric_qualification.py --build <原GUI证据目录> --output <新资格目录>`
登记独立的发布前队列。先在原GUI执行标准导出并将`export-state.txt`写为RUNNING／PASS／FAIL；
该队列只读取回执，校验固件SHA及身份，然后自动运行正式逐字AXI数字门禁、三仓软件与RTL、
两组真实XFFT及官方模型。成功不重复综合／实现，不自动上板；硬件及人工资格保持pending。
源文件提交后冻结，失败即停并保留现场，不能将iteration证明当作正式资格或沿用旧固件的MTS结果。

数值资格通过后按[上板发布与资格标准](../BOARD_RELEASE_QUALIFICATION_STANDARD.md)执行current发布。
当前身份统一在`t510_core_contract.py`；打包同时验证控制器、看门狗、尺度、增益、固定补偿、SPEC长度及内部Python依赖。
已完成的三组件交付和事故修复队列已删除。现有任务记录继续只读显示，不提供旧任务的接管或恢复入口。

```bash
build/test-venv/bin/python -m pytest -q tests/test_t510_task_status.py tests/test_t510_independent_rtl_check.py
python3 scripts/t510_task_monitor_ui_check.py --url http://127.0.0.1:8090/ --output <新的证据目录>
```

浏览器检查使用独立无头Chromium；运行态、日志切换、失败和断连在临时端口隔离服务上模拟，
不修改真实任务证据。桌面及手机截图、检查结果保存到指定证据目录。
