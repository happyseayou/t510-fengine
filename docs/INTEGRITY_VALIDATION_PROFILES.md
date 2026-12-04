# 完整性修复的分层验证

日常迭代先运行定向完整性检查，正式发布再执行完整数字/真实IP门禁。
快速反馈目标为3–5分钟，属于预计耗时，实际进度与完成时间以结果文件为准。
快速入口支持选择用例；完整性及顶层控制修改后，诊断构建重新执行全部快速用例。

## 快速迭代

```bash
python3 scripts/t510_timing_integrity_check.py \
  --output build/integrity-fast-<唯一编号>
```

默认的11个用例包括：

| 检查 | 目的 |
| --- | --- |
| 首错/时间/FFT检查器 | 整帧跳时、64位回绕、合法停顿、STOP保留、bin/TLAST/帧时间、跨域快照 |
| 输出容量预留 | 接收端停读、4028/4096近满、计数回绕、并发预留/输出、清除及排空，不超额分配帧空间 |
| AXI控制 | 诊断窗口的相对/绝对地址、读回及请求恰好一次 |
| 顶层故障控制 | 故障停止并锁定，STOP保留首错，软复位/新接收身份清除，CMAC故障反馈及共同PPS停止输入连线 |
| SPEC打包 | 最后一拍的时间、身份和频道错误进入原包的失效标志 |
| correction ingress | 原始时间减固定公共等待、流水线保持 |
| coarse metadata | 两种采样率、动态身份/历史标志、背压及清除 |
| v6 descriptor FIFO | 数据与完整64位时间/接收身份跨钟保持 |
| PFB ingress control | 输入首字元数据归属及接受拍控制 |
| 编号样本完整路径 | 全部8路、CDC→PFB serializer→FFT替身→输出CDC逐样本/时间对应 |
| ADC缺拍反例 | 原先1025个错误有效拍全部失效，首错expected/actual=5200/5204 |

编号样本用例保留20个输入帧，使8抽头PFB预热、接收身份切换和历史窗口恢复都有覆盖。
它使用零FIR和快速FFT替身，不能作为真实FFT数值或硬件相位资格。
快速档不执行整机逐字AXI系数装载和两组真实XFFT，也不重复MTS或启动设备接收。
每个用例验证完成标志及错误日志，任一失败即停；已通过的少量用例不冒充整个快速档通过。

只修改某个局部检查器时，还可显式选择最小回归：

```bash
python3 scripts/t510_timing_integrity_check.py \
  --output build/integrity-unit-<唯一编号> \
  --cases tb_feng_integrity tb_coarse_data_time_gap tb_spec_packet_integrity tb_feng_ctrl_axi
```

这组检查通常约一分钟，但不覆盖完整PFB/CDC路径。数据通路、模型/身份、时基或跨钟改变后，
继续使用默认11项。软件行为变化再加对应的Python/Rust测试，不为每次RTL局部改动重复整个Web/GPU/存储矩阵。

## 诊断固件构建

仅在已attach的Vivado GUI中提交一次完整队列：

```tcl
source /home/astrolab/F-engine/scripts/t510_correction_verified_build.tcl
::t510_correction_build::start \
  /home/astrolab/F-engine/build/integrity-diagnostic-gui-<唯一编号> \
  /home/astrolab/F-engine/build/integrity-diagnostic-gui-<唯一编号>/quick \
  /run/media/astrolab/data/xilinx-ep/Vivado/2022.2 8 1 diagnostic paused
```

`diagnostic`顺序执行源内存/DSP映射、全部11项快速结构检查、整机综合及内存/源保护/资源检查、
实现opt/place/phys_opt/route和bitstream。时序、资源、DRC门禁保持原标准；任一失败即停并保留证据。
提交后源文件冻结；快速证明按源哈希、完整步骤、完成标志及错误日志重新核对。
它不执行真实XFFT数值门禁，明确记录`numeric_qualified=false`、`science_qualified=false`和
`release_qualified=false`，用途是取得实机首错证据，不能作为生产或科学资格。
固件生成后仍需检查最终报告和身份，再按诊断用途进行current发布及实机测试；队列不自动上板。

## 发布门禁

```bash
build/test-venv/bin/python scripts/t510_integrity_validation.py \
  --output build/integrity-qualification-<唯一编号>
```

该入口保持完整正式数字RTL（逐字AXI）、软件、独立RTL、两组真实XFFT及官方模型比较。
此轮同规格历史耗时约2小时17分钟，属于数值发布门禁，不是日常修改的默认反馈周期。
其后仍需GUI综合/实现/bitstream及报告检查、current发布和真实双板同步/相位/FX/FB验收。
快速档PASS不能替代上述门禁，不改变现有科学标准或历史结论。

## 本轮证据

按用户要求，原完整队列`build/multiboard-integrity-validation-20261203-01`已取消，
终态为`CANCELLED`；保留中断前通过的检查及原始日志，不恢复或重复提交。
原9项快速队列`build/integrity-fast-20261203-01`全部通过，其后顶层控制发生修改，
诊断构建必须重新执行现行11项，不能沿用原9项作为当前全部源码的证明。
新增顶层短验证`build/integrity-top-control-20261203-04`通过，证明故障锁停、STOP保留、
新接收身份/软复位清除及跨钟反馈连线；真实共同PPS和硬件相位仍待实测。

用户要求停止原诊断构建`build/integrity-diagnostic-gui-20261203-01`并应用时序补丁，
该队列终态为`CANCELLED`，日志、报告和检查点保留于其`user-stop-preserved/`。
补丁已应用到主源码：首错数据健康时预采集并在原出错边沿锁定；输出FIFO水位计算与帧容量判断分拍。
64位时间、数据/身份绑定、4096拍FIFO及原64拍余量不变，新增近满/停读容量验证。
隔离短测见`build/integrity-timing-repair-20261203-01/`，物理时序须由新完整GUI队列证明。

所有已登记任务见[只读任务页](http://192.168.100.192:8090/)。
