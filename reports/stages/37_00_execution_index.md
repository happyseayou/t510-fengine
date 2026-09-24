# Stage 37：可调增益与 50 Ω ADU

状态：验收完成；2026-09-24 用户确认恢复八路独立 50 Ω 接线，TG 关闭、板卡停流。初始执行记录始于 2026-09-22，最终结论见[37-05 验收与交接](37_05_acceptance.md)。

## 合同

逐 ADC TIME/SPEC 独立倍率 1/16～16、Q5.12；DSA 0～27 dB 整数。
1 倍为原 current 默认尺度，保留 QMC 16383/8192、PFB shift16、FFT 0x0556。
完整 configure 恢复倍率 1 和 DSA 0；普通停启保持。仅停流且未 armed 时设置。
50 Ω 下 I/Q 各分量标准差目标约 10 ADU、范围 8～12，历史实测与预测必须区分。
完整用户说明见[增益说明](../../docs/GAIN_CONTROL.md)。

## 初始实现快照（当时尚未发布）

- `GET/POST /api/v2/gain`、Rust 请求验证、capabilities/OpenAPI/help、参考客户端。
- Python Q5.12 校验、实际硬件回读、完整 configure 默认设置、更新事务日志、START/SYNC 的失效保护和跨 helper 硬件互斥。
- FPGA 两组八路 shadow/bank、跨时钟域提交与计数快照、启动门控。
- TIME 弹性乘法/舍入/饱和；SPEC 宽位乘法的三阶段 DSP 分解与 PFB 流水线接入。
- 数值身份 V2、历史 V1 解释、逐路倍率与完整 DSA 配置摘要、上板门禁增益快照。
- 默认 core 源码身份更新为 0x00010037。current release SHA 为零且两类参考源 pending；旧 bitstream 不能作为新源码发布证明。

## 已完成验证

- Python 全套：259 tests，OK，9 skipped；`build/gain-check/python-tests.log`。
- Board Agent Rust：10 tests PASS（包含新增 gain HTTP 路由与请求验证）。
- 仓库卫生、Markdown 链接检查通过。
- XSim：`tb_adc_gain`（随机背压、逐路算术、sample0、饱和计数、CDC）、`tb_feng_ctrl_axi`、`tb_axi4_to_axil_bridge` PASS。
- 原完整 RTL 队列已结束，五项全部 PASS：增益、控制寄存器、AXI 桥、PFB、顶层烟雾测试。证据：`build/gain-rtl/results.json` 及对应日志。

## 原任务恢复入口

完整本地回归队列已经提交：

```text
python3 scripts/t510_gain_rtl_check.py
原进程 PID: 3795956
原工具 session: 2458
证据: build/gain-rtl/
```

2026-09-22 继续构建时已核验原队列完成，五项全部 PASS，没有重跑原队列。

GUI MCP 已提交后续完整队列，入口为 `scripts/t510_gain_verified_build.tcl`，当前证据目录为 `build/gain-build-20260922-02/`，状态见 `state.txt`：

```text
真实 XFFT gain 1（两帧八路）→ AMD 位精确核对
→ 真实 XFFT 八路混合倍率（两帧八路）→ AMD 位精确核对
→ synth_1 → impl_1（opt/place/phys_opt/route）→ write_bitstream
```

首次队列 `build/gain-build-20260922-01/` 在 XSim 参数设置时报 Tcl 解析错误，尚未启动仿真或综合，失败记录保留。已改用 `set_property -dict` 传递以 `-` 开头的参数，修复后提交第二次队列。

2026-09-22 14:24:37 首组真实 XFFT 已进入 GUI 的 XSim 编译，`xvlog` 进程正常启动，当前启动日志无错误；完整后续队列已预先武装。按仓库长任务规则停止轮询并交还控制权。

同一 attached GUI 自动接续，任一门禁失败即停止；保留源码 SHA256，并在阶段间拒绝源文件漂移。真实 IP 门禁完成前不重置旧综合/实现结果。队列已武装不等于真实 IP 验证、综合或 bitstream 已完成。恢复时必须先查看原状态及证据，不重复提交。

## 当时待完成事项（结果见下文）

1. 原 PFB 与顶层回归已通过；后续补强硬件拒绝写入及独立 reset 边界测试。
2. 恢复时核验已提交队列的真实 XFFT 数值结果和 AMD 模型逐样本核对证据；尚未宣告通过。
3. 已提交队列自动在两组真实 IP 门禁通过后武装 synth→impl→write_bitstream；检查原队列最终状态，不重复提交。
4. 用户通知构建完成或要求继续后，核验 routed 时序/DRC/route、导出 actual SHA；执行 current 发布及两类参考源标准资格。
5. 完成 Stage 37 50 Ω / DSA 扫描与目标 ADU 验证脚本及实际采集，封存逐 ADC 倍率—实测 ADU—预测误差—饱和表。当前没有新板端测量，文档中的非 1 倍数据全部仍是预测。
6. 验证采集 manifest 确实保存完整 gain/scaling 及 STOP 前饱和快照，背景摘要覆盖两组倍率；检查新增文件的部署清单及稳定 Python 控制入口。运行发布前最终回归。

实现工作尚未完成；上述待办不得标为已验收。

## 2026-09-22 状态复查：真实 IP 门禁失败

原第二次队列于 15:33:16 进入 FAILED，首组仿真实际运行约 66 分钟 42 秒。在仿真时间 1323395 ns，`sim/tb_pfb_channelizer.sv` 的 PFB 输出逐样本比较失败：部分分量实际为 11，参考为 12。比较位置是 XFFT 输入前的 PFB 数据，不能据此归因于 AMD FFT 算法或判定一定是增益 RTL 错误；需定位参考模型、帧历史及数据通路。

首组未 PASS，第二组及综合/实现/bitstream 均未启动；失败现场、输入 dump 和 GUI 日志保留。XSim 进程仍存在不代表仿真仍推进，日志已执行 `$finish`。尚未修复或重新提交。

## 定位与修复：旧帧 RAM 提前覆盖

失败现场 `failure-registers.txt` 显示写指针 `fill_bin_idx=1147`，而实际 RAM 读命令地址 `read_cmd_idx=1146`，写入已经越过读取位置。八帧环形 RAM 在 `feed_active` 时复用最旧帧，但没有对真实 XFFT 输入握手导致的读流水线停顿做覆盖保护。

独立计算见 `build/gain-build-20260922-02/overwrite-diagnosis.json`：在失败 phase 1131，将第 0 帧样本替换为第 8 帧，所得全部 16 个 I/Q 分量与失败日志逐项一致（原期望均为 12；部分实际降为 11）。因此根因是帧历史损坏，不是舍入算法或 AMD FFT 数值差异。普通 FFT 模型始终就绪，旧回归未覆盖这个入口停顿。

修复 `rtl/pfb_channelizer.sv`：按已执行的 RAM 读命令记录本帧读取进度；仅在地址已读取后允许覆盖，同时停住 serializer 和输入握手，避免读写同地址碰撞。新增 gain 1 / 八路混合倍率、FFT TREADY 延迟 128 周期的逐样本回归，检查保护确实触发、输出及 sample0 完整。

真实 IP 定向增益用例仅加载一次完整系数，非法加载及重复切换检查留在普通完整回归，减少长仿真重复开销。未降低逐样本比较标准。

修复后完整队列准备为：七项本地 RTL 回归 → 两组真实 XFFT 与 AMD 模型逐样本核对 → GUI 综合 → 实现 → bitstream；任何失败均停止。修复已写入源码，验证结果待队列完成，不提前宣告通过。

修复后队列已于 15:47 提交至同一 GUI，当前证据目录 `build/gain-build-20260922-03/`，状态见 `state.txt`。健康检查确认修改后的全部 RTL/testbench 编译成功，本地回归进程正常推进；完整后续队列已预先安排。按长任务规则停止轮询，等待完成通知或继续指令后检查原队列最终证据。

## 第三次队列结果及测试注入修正

`build/gain-build-20260922-03/` 于 15:51:20 停止。增益单元、控制、AXI 桥、默认 PFB 四项 PASS；低幅度 gain 1 + 延迟就绪用例已完成两帧逐样本检查，随后输出停顿计数断言失败（0x80a9）。真实 IP 和综合尚未启动。

测试原先强制模型的 `data_output_ready=0` 来延迟入口握手，该信号也驱动模型的输出停顿事件，因而把人为入口延迟错误计作输出停顿。现为简化模型增加独立 `input_ready_enable`，只控制 TREADY 和输入接受，测试改为强制此信号；零输出停顿断言保持不变。此控制仅位于 `T510_SIM_FFT_MODEL` 分支，不改变真实 IP 或综合电路。

第四次完整队列 `build/gain-build-20260922-04/` 已于 15:56 提交。健康检查确认修改后的 RTL/testbench 编译完成、本地回归进程正常推进。后续真实 IP 与 synth→impl→bitstream 自动接续仍已安排；按规则停止轮询，尚未宣告本次最终验证通过。

## 数值资格通过并接续完整构建

第四次队列的七项本地 RTL 回归全部 PASS；gain 1 和八路混合倍率两组真实 XFFT 均 PASS，分别核对两帧、八路、65,536 个复数样本，AMD 位精确模型差异为零。证据为 `build/gain-build-20260922-04/rtl/results.json` 及 `case1-verified.json`、`case2-verified.json`。

队列在 17:41:19 准备构建时发现 GUI 仍指向已不存在的旧 Stage 36 pre-bitstream hook，故按门禁停止。已对照历史 GUI 日志和执行报告，确认 current hook 保留同样的 setup/hold/pulse-width、精确 slack 及 routing error 检查；将项目 hook 显式迁移到 `scripts/t510_pre_bitstream_gate.tcl`。全部源码和数值证据哈希重新核验一致，未重跑已通过的仿真。原错误状态另存 `pre-build-hook-failure.txt`，迁移记录为 `build-resume-check.json`。

通过同一 attached GUI MCP 启动全新 synth_1，并武装自动 impl_1→write_bitstream 接续；确认 `CONTINUATION_ARMED=1`。构建尚未完成，下一次恢复需检查原构建状态与最终时序/DRC/bitstream 证据，不能将旧发布物作为本次结果。

## 2026-09-23 构建完成核验与导出

用户通知完成后，GUI MCP 确认 synth_1 为 `synth_design Complete!`，impl_1 为 `write_bitstream Complete!`，自动接续 armed=0。bitstream 于 00:16:32 成功完成；源码 SHA256 与真实 IP 验证时完全一致。

写 bitstream 前最终门禁 PASS：WNS +0.004 ns，TNS 0，WHS +0.010 ns，WPWS +0.052 ns；setup、hold、pulse-width failing endpoints 均为 0，314,836 条可路由 nets 全部完成，routing errors=0。实现日志 DRC 0 Errors；另有 `Vivado 12-1790` IP 评估许可证 Critical Warning，须随最终报告保留，不能将其描述为无警告构建。

原始 bitstream SHA256：`df290a2bc1cb1ec2bbd486c2f5364e31c11b907b48e46e9926f6abdffc464e12`。

01:36 通过原 attached GUI 提交标准完整导出 `scripts/t510_export_current_project.tcl`，包括最终 timing/route/DRC/methodology/utilization 报告、routed DCP、BD 校验、bit/HWH/XCI。当前状态 `exporting`，GUI 已进入 `open_run impl_1`；导出完成与否须恢复时检查 `state.txt`、`build/vivado/latest/reports/build_summary.txt` 及产物，不能复用旧导出结论。尚未更新发布元数据、部署或执行板端资格/50 Ω 实测。

## 2026-09-23 导出核验、current 准备与双参考资格队列

原 GUI 导出 `build/gain-build-20260922-04/state.txt` 为 `export_complete`；标准导出报告确认 synth 与 bitstream Complete、WNS +0.004 ns、WHS +0.010 ns。`scripts/t510_build_latest.sh` 已核验 RFDC 产物、复制至唯一 `overlay/` current。导出 bit 与原 bit SHA256 均为 `df290a2bc1cb1ec2bbd486c2f5364e31c11b907b48e46e9926f6abdffc464e12`。

`config/t510/current_release.json` 与 `config.example.json` 已更新真实 SHA；`t510_current_release.py --allow-unqualified` PASS，两参考仍为 pending。板端发布清单加入 `python/t510_gain.py`；稳定 `FEngineController` core 版本改为 0x00010037，加入读取及应用增益方法。本地 Python 259 项 PASS（9 skipped），Agent Rust 10 项 PASS，接收机 Rust 72 项 PASS。

板端当前旧 Agent 返回 `PL_NOT_CONFIGURED`，watchdog 报告 hardware.selected=false、streaming=false。资格队列 preflight 仅接受该精确 409 状态作为安全未配置前置证据，其它 HTTP 错误仍失败。

完整队列 `scripts/t510_qualify_current_queue.py` 已提交至 `build/qualification/current-20260923/`：板端 current 包构建 → 板载 TCXO 40+40 MTS / 安装 / 五模式 → 外部 10 MHz 40+40 MTS / 安装 / 五模式与 scheduled PPS。任何失败停队列且保留证据。健康检查确认 wrapper 正常、cargo-zigbuild 正在编译 Agent；根据长任务规则此时交还控制权。两参考与 Stage 37 50 Ω 实测尚未宣告通过，后续恢复必须先检查原 queue-state 与日志。

## 2026-09-23 资格队列失败与恢复前置条件

原 `build/qualification/current-20260923/queue-state.json` 为 FAIL，板端包构建 PASS，板载 TCXO 的 MTS discovery 初始化在 0/40 周期失败：`HOT_UPDATE_CLOCK_PREFLIGHT_FAILED`，LMK 现态未通过时钟身份/锁定门禁。该队列在既有板端 Agent 返回 `PL_NOT_CONFIGURED` 后仍直接走了 clock-preserving preflight；冷板时钟可能尚未初始化。失败清理尝试静音超时。

随后主机到板卡 `192.168.100.117` 的 ARP 为 FAILED，ping 100% 丢包，TCP 22/8010 不通；管理网网关与接收机仍可达。板卡状态无法从软件核验，当前不继续远程改写或重复提交资格。已异步请用户检查板卡电源/管理网并恢复连接。

已准备恢复修复：`scripts/t510_clock_bootstrap.py` 在明确 `PL_NOT_CONFIGURED` 且板载 TCXO 时先用正式 TICS 配置初始化 LMK，再验证 clock-preserving readback；脚本加入板端包和资格队列，并把后续 MTS 初始化异常 details 写入 checkpoint。修复后本地 Python 259 项 PASS（9 skipped）。板卡恢复后先只读核验时钟/PL/服务和静音状态，再构建新包并用新证据目录重提完整双参考资格队列；旧失败现场不可覆盖。

## 2026-09-23 板卡恢复与重提

用户询问后，板卡 `192.168.100.117` ping/SSH 恢复，Agent/watchdog 服务 active。只读确认 PL state=`unknown`、Agent 返回精确 `PL_NOT_CONFIGURED`、watchdog `selected=false` 且 `streaming=false`；管理网正常。未复用失败队列。

冷启动时钟修复已加入板端包，Python 259 项 PASS（9 skipped）。新完整双参考资格队列提交至 `build/qualification/current-20260923-retry1/`，板端包重建 PASS，原队列进程健康进入 `onboard_tcxo` 阶段；继续执行时须先看该目录 `queue-state.json` 及子目录 checkpoint。按长任务规则健康启动后停止轮询交还控制权；不预报 MTS 或五模式已通过。

## 2026-09-23 TCXO MTS PASS、安装与接口修复

`build/qualification/current-20260923-retry1/onboard_tcxo/` 完成 TCXO discovery 40/40 与 fixed 40/40，均 PASS；catalog finalizer 对 bitstream SHA、core 版本、MTS targets 认证 PASS。安装前 restage_board 因板端 root Python 生成的 `__pycache__` 文件普通用户无法 `rsync --delete` 而停止；静音清理成功，无 cleanup_errors。已修复资格队列及板端时钟 bootstrap 的 `PYTHONDONTWRITEBYTECODE` 传递。

已把已认证的板载资格 catalog 复制到唯一 current 配置，并运行标准 `t510_publish_board.sh --install`，板端当前 Agent/watchdog 均 active、core 0x00010037、停流，bitstream SHA 正确。发布后 GET gain 曾返回 UNKNOWN_COMMAND，定位为 `python/t510_hw.py` CLI COMMANDS 漏映射；现已补齐 `gain-status`/`gain-apply`，加入定向测试并重新发布。GET /api/v2/gain 回读 8 路正常，`UNCONFIGURED` 为尚未完整 configure 的预期安全状态。

旧 TCXO 40/40 两份证据经 `QualificationQueue.validated_reuse_discovery/fixed` 严格复核 PASS。新完整双参考队列提交 `build/qualification/current-20260923-retry2/`，板端包构建完成、onboard_tcxo 资格进程健康运行；随后将自动接续五模式和外部参考。按长任务规则停止轮询，恢复时先查原状态，不能重交或将 MTS PASS 等同于五模式 PASS。

## 2026-09-23 高速接收链路故障，资格队列停在首个模式

原 `build/qualification/current-20260923-retry2/queue-state.json` 为 FAIL：板载 TCXO 的 discovery/fixed 40+40 已验证复用，catalog 安装完成，但首项 `160_time_only` 60 秒板端/主机门禁失败，因此其余四模式和外部参考未启动。门禁原始证据在 `onboard_tcxo/160_time_only_gate.json`、`160_time_only_gate_host.json`；未把本次失败标为资格通过。

具体表现为板端 QSFP `module_present=true`、GT 锁定且发射就绪，但 `rx_aligned=false`、`rx_status=false`、`local_fault=true`；本窗口创建约 4,415 万 TIME UDP 帧，`tx_frames_sent=0`。接收机 24 个流收包均为 0。对 `192.168.100.162` 的只读现场检查显示原 `enp1s0f0np0` 接口不存在，`lspci` 亦无 Mellanox NIC；内核历史日志在 9 月 13 日记录该网卡链路断开及 cable unplugged，随后设备卸载。该证据将问题定位在高速物理链路/接收机网卡当前缺席，无法靠降低接收门禁或调整数字增益解决。此前门禁中的 TCXO/时序参考锁定正常；10 MHz/PPS 接线不是本次 0 包的直接原因。

失败后门禁 STOP 成功，`board_idle.streaming=false`；资格队列的 `failure_mute` 退出码 0，`cleanup_errors=[]`。板端当前 `t510-agent.service` 和 `t510-ref-watchdog.service` 运行，core/增益配置在失败门禁记录中为 0x00010037 / 八路 1 倍且 `gain.valid=true`。需先恢复接收机 PCIe Mellanox 网卡和 QSFP 链路，再新建证据目录运行完整双参考资格队列；原失败目录只读保留，已通过的两组 TCXO MTS 证据可按严格哈希/配置检查复用。

## 2026-09-23 高速链路恢复，完整双参考队列重提

用户恢复硬件连接后只读核验：接收机重新枚举 ConnectX-7，`enp1s0f0np0` 为 100 Gb/s、`LOWER_UP`、`Link detected: yes`；板端 QSFP `link_up=true`，Agent 回读停流、DAC 静音、增益配置有效。原 retry2 队列仍为 FAIL，未覆盖失败证据。

新队列提交到 `build/qualification/current-20260923-retry3/`，完整顺序为 current 包构建 → 板载 TCXO 经严格验证复用的 40+40 MTS → catalog 安装及五模式 → 外部 10 MHz 40+40 MTS、安装、五模式及 scheduled PPS。健康启动检查显示包构建完成、板载资格进程正常运行，已通过前置检查并载入两份 MTS 证据，进入 catalog 安装；外部阶段尚未开始。按长任务规则交还控制权，恢复时先检查原队列最终状态和证据。

## 2026-09-23 接收服务热插拔后失效，恢复并重提

retry3 原队列在首项 `160_time_only` 失败。板端 QSFP 物理健康、`tx_frames_sent=44,088,910`；接收机网卡收到约 3750 万包且无 CRC 错误，但接收服务所有流均 0 包。接收机 systemd 日志表明服务在 9 月 13 日网卡缺席时自动启动，报 `worker 0 fanout socket open failed: No such device`，此后进程维持 active、HTTP 可访问，却没有 fanout 接收工作线程。该状态在热插拔网卡恢复后未自动修复；不能把 `systemctl active` 或网卡收包单独当作接收服务就绪。

板端门禁 STOP 成功、失败静音清理成功。于停流状态重启 `t510-time-rx.service`，检查到 16 个 `t510-fanout-*` 工作线程已建立；板端仍停流、DAC 静音、QSFP `link_up=true`。新完整双参考队列提交到 `build/qualification/current-20260923-retry4/`；健康启动时包构建完成，板载 TCXO 的旧 40+40 MTS 证据经验证复用，正在 catalog 安装。retry3 失败证据保留，不宣告五模式或外部参考已通过。

## 2026-09-23 双参考资格通过

恢复时核验原 `build/qualification/current-20260923-retry4/queue-state.json` 为 PASS、phase=complete。板载 TCXO 与外部 10 MHz 各自的 discovery/fixed MTS 均为 40/40 PASS；两种参考下的 `160_time_only`、`160_spec_only`、`160_time_spec`、`320_time_only`、`320_spec_only` 共十项 60 秒门禁 `ok=true`、errors=[]。外部参考的 scheduled PPS 亦 `ok=true`、errors=[]。两个子队列 catalog 安装完成，current catalog 中两种参考均标记 qualified。原队列进程正常结束，没有中途门禁失败或借用旧五模式结果。

此结论仅是 current 固件/传输/时钟资格；Stage 37 八路独立 50 Ω 的倍率—ADU 实测、边界倍率、DSA 单音响应仍未完成。下一步在用户确认八路负载实际连接后，按 320 MS/s、中心 200 MHz、板载 TCXO、DSA 0 dB 采集倍率序列和饱和计数。

## 2026-09-23 八路 50 Ω 增益实测启动与时钟切换修复

用户确认八路 ADC 各接独立 50 Ω 负载。首次扫描 `gain-adu-20260923-01` 在外部参考直接切换板载 TCXO 的完整 configure 中发生 DAC0 RFDC Reset state 6 超时，未取得 ADU 数据；失败现场和日志保留。失败清理发现 DAC mask=255，已立即通过板端硬件控制强制 STOP、DAC mask=0 并回读两项均安全。之后只读确认板载 TCXO profile 正确，PLL1/PLL2 锁定、停流、DAC 静音；增益配置处于 CONFIGURING，必须由后续完整配置恢复。

针对已确认的板载时钟，扫描脚本改用已资格验证的 clock-preserving configure，且失败终结器通过板端硬件 SSH 强制 STOP 与静音并回读，不再仅依赖 Agent STOP。扫描脚本位于 `scripts/stage-37/t510_stage37_adu_scan.py`，当前会按 1、0.5、1.2、2、4、1/16、16 倍及基准驱动的逐路 adaptive 倍率一次性执行 TIME/SPEC 成对抓包和数值检查。新完整队列在控制主机提交为 `build/adu-scan/current-20260923-02/`；健康启动已越过 DAC0 原失败点，1 倍 TIME 的配置和增益回读完成。按长任务规则交还控制权，恢复时先检查原 `state.json` 及各相位证据；此时未宣告任何 Stage 37 50 Ω 实测结果。

## 2026-09-23 50 Ω 倍率扫描完成

用户通知停止后核验原 `build/adu-scan/current-20260923-02/state.json` 为 PASS，八种设置（1、0.5、1.2、2、4、1/16、16、逐路建议倍率）的 TIME/SPEC 共 16 相位均 PASS。每相位完整性错误为空，原始抓包累计 8,787,114,880 字节。最终强制 STOP/DAC 静音回读成功，板端 core=0x00010037、停流、DAC mask=0、增益 VALID，未将中间失败数据算入实测。

八路独立 50 Ω 的 DSA 噪声基准队列 `t510-dsa-noise-20260923.service` 已完成，原 `build/dsa-noise/current-20260923-01/state.json` 为 PASS；0、20、23、27 dB 各自 TIME/SPEC 共八相位 PASS，完整性错误及增益饱和增量均为零。终态板卡停流、DAC 静音、增益有效，八路 DSA 为 27 dB，SSA TG 回报关闭。逐路结果见 [37_02_dsa_noise_baseline.md](37_02_dsa_noise_baseline.md)。受控单音响应待接线实测。

用户完成单路接线后，ADC0 受控单音队列 `t510-dsa-tone-adc0-20260923.service` 结束且 `build/dsa-tone/current-20260923-adc0-run01/state.json` 为 PASS。20/23/27 dB 三档均在 bin 3201 见主峰；相对 20 dB 的 23/27 dB 净功率响应为 −2.796/−6.584 dB，误差 +0.204/+0.416 dB。六次 TG 开/关原始谱无完整性错误、无增益饱和，最大 IQ16 幅度 5558。TG 和板卡均安全收尾。详情见 [37_03_dsa_tone_adc0.md](37_03_dsa_tone_adc0.md)。其余七路的单音响应仍待逐路接线验证。

ADC1 受控单音队列 `t510-dsa-tone-adc1-20260923.service` 正常结束，原 `build/dsa-tone/current-20260923-adc1-run01/state.json` 为 PASS。23/27 dB 相对 20 dB 的实测净单音功率变化为 −2.901/−6.803 dB，误差 +0.099/+0.197 dB；三档主峰均为 bin 3201，六次抓包无完整性错误或增益饱和，最大 IQ16 幅度 5172。在线复核 TG 关闭、板卡停流、DAC 静音、接收机 0 包/秒。ADC0/1 对照与待测通道见 [37_04_dsa_tone_per_adc.md](37_04_dsa_tone_per_adc.md)。

ADC2 受控单音队列 `t510-dsa-tone-adc2-20260923.service` 正常结束，原 `build/dsa-tone/current-20260923-adc2-run01/state.json` 为 PASS。23/27 dB 相对 20 dB 的实测净单音功率变化为 −2.893/−6.806 dB，误差 +0.107/+0.194 dB；三档主峰均为 bin 3201，六次抓包无完整性错误或增益饱和，最大 IQ16 幅度 5090。TG 已关闭、板卡停流且 DAC 静音，ADC0～2 逐路对照已更新至 [37_04_dsa_tone_per_adc.md](37_04_dsa_tone_per_adc.md)。

ADC3 受控单音队列 `t510-dsa-tone-adc3-20260923.service` 正常结束，原 `build/dsa-tone/current-20260923-adc3-run01/state.json` 为 PASS。23/27 dB 相对 20 dB 的实测净单音功率变化为 −2.983/−7.018 dB，误差 +0.017/−0.018 dB；三档主峰均为 bin 3201，六次抓包无完整性错误或增益饱和，最大 IQ16 幅度 5150。TG 已关闭、板卡停流且 DAC 静音，ADC0～3 逐路对照已更新至 [37_04_dsa_tone_per_adc.md](37_04_dsa_tone_per_adc.md)。

ADC4 受控单音队列 `t510-dsa-tone-adc4-20260923.service` 正常结束，原 `build/dsa-tone/current-20260923-adc4-run01/state.json` 为 PASS。23/27 dB 相对 20 dB 的实测净单音功率变化为 −3.117/−7.207 dB，误差 −0.117/−0.207 dB；三档主峰均为 bin 3201，六次抓包无完整性错误或增益饱和，最大 IQ16 幅度 4798。TG 已关闭、板卡停流且 DAC 静音，ADC0～4 逐路对照已更新至 [37_04_dsa_tone_per_adc.md](37_04_dsa_tone_per_adc.md)。

ADC5 受控单音队列 `t510-dsa-tone-adc5-20260923.service` 正常结束，原 `build/dsa-tone/current-20260923-adc5-run01/state.json` 为 PASS。23/27 dB 相对 20 dB 的实测净单音功率变化为 −2.783/−6.674 dB，误差 +0.217/+0.326 dB；三档主峰均为 bin 3201，六次抓包无完整性错误或增益饱和，最大 IQ16 幅度 5269。TG 已关闭、板卡停流且 DAC 静音，ADC0～5 逐路对照已更新至 [37_04_dsa_tone_per_adc.md](37_04_dsa_tone_per_adc.md)。

ADC6 受控单音队列 `t510-dsa-tone-adc6-20260923.service` 正常结束，原 `build/dsa-tone/current-20260923-adc6-run01/state.json` 为 PASS。23/27 dB 相对 20 dB 的实测净单音功率变化为 −2.922/−6.887 dB，误差 +0.078/+0.113 dB；三档主峰均为 bin 3201，六次抓包无完整性错误或增益饱和，最大 IQ16 幅度 5266。TG 已关闭、板卡停流且 DAC 静音，ADC0～6 逐路对照已更新至 [37_04_dsa_tone_per_adc.md](37_04_dsa_tone_per_adc.md)。

ADC7 受控单音队列 `t510-dsa-tone-adc7-20260923.service` 正常结束，原 `build/dsa-tone/current-20260923-adc7-run01/state.json` 为 PASS。23/27 dB 相对 20 dB 的实测净单音功率变化为 −2.933/−6.900 dB，误差 +0.067/+0.100 dB；三档主峰均为 bin 3201，六次抓包无完整性错误或增益饱和，最大 IQ16 幅度 5040。全部八路的 48 次 TG 开/关抓包及逐路响应均 PASS；TG 已关闭、板卡停流且 DAC 静音，汇总见 [37_04_dsa_tone_per_adc.md](37_04_dsa_tone_per_adc.md)。

八路队列完成后，在 TG 关闭、板卡停流条件下，经增益 API 将八路 DSA 从 27 dB 全部恢复 0 dB，TIME/SPEC 倍率保持 1；[最终恢复记录](../../build/dsa-tone/current-20260923-final/restore.json)与硬件回读 PASS。2026-09-24 用户确认给 ADC7 接回独立 50 Ω，八路负载接线恢复。只读在线复核 TG 关闭、板卡停流、DAC 静音、八路 DSA 0 dB 且数字倍率 1、接收机 0 包/秒。

逐路结果、线性预测误差和三个指定 bin 见 [37_01_adu_measurement.md](37_01_adu_measurement.md) 与完整 [adu_table.csv](../../build/adu-scan/current-20260923-02/adu_table.csv)。1 倍 TIME 全八路达标，SPEC 的 ADC3 I/Q 中位数分别为 7.932/7.930 ADU，略低于 8；1.2 倍 TIME/SPEC 和 3134、3182、3328 全部达标。以实测 1 倍为基准计算并复测的逐路倍率，TIME I/Q 范围 9.429～10.277、SPEC 全频中位数 9.838～10.154 ADU，三个指定 bin 全部达标，饱和增量全零。最后保留逐路建议倍率且停流；完整 configure 会恢复 1 倍。

上述倍率扫描本身的 DSA 全部为 0 dB。随后另行完成 0、20、23、27 dB 的各档 50 Ω 噪声基准及八路 20/23/27 dB 受控单音响应，不把 0 dB 噪声表外推到其他 DSA 设置；最终范围和限制见[验收报告](37_05_acceptance.md)。
