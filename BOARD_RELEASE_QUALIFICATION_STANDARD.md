# 上板发布与资格标准流程

标准入口：

```bash
PYNQ_SUDO_PASSWORD=xilinx python3 scripts/t510_release_qualification.py \
  --reference onboard_tcxo
```

参考源只能为 `onboard_tcxo` 或 `external_10mhz`。队列固定执行：预检 → MTS discovery
40 次 → fixed 40 次 → catalog finalize/install → 五个合法模式各 60 秒 → 结果封存。
五个模式是 160 TIME、160 SPEC、160 TIME+SPEC、320 TIME、320 SPEC；丢包、序号断点、
FIR 饱和、FFT 溢出和接口错误必须全为零。证据写入
`build/qualification/latest/<reference>/`。失败时队列立即停流、DAC 静音并保留现场。

外部参考首先选择 CLKin2，必须同时证明 PLL1/PLL2 锁定、PPS 计数增长和
`pps_recent=true`。discovery 按 RFDC 12-cycle 量化规则生成目标；DAC 没有共同确定性目标
时使用单设备相对对齐 `-1`。五模式之后，在 160 TIME+SPEC 下追加 scheduled-PPS 门禁：
目标至少为当前 PPS＋5；标准队列为无状态 helper 的启动时间预留 30 个 PPS。门禁验证目标沿
提交、TIME/SPEC 首包身份和 sample0、目标前无数据，
并连续 10 秒保持零丢包。全部通过才把 `external_10mhz` 写为 `qualified`。

未接线时只运行：

```bash
python3 scripts/t510_release_qualification.py --reference external_10mhz --dry-run
```

发布遵循 current-only 和 fix-forward：接收机先用 `scripts/t510_publish_receiver.sh`，板端再用
`scripts/t510_publish_board.sh`；交换后失败时保留新 current、停止服务和保存证据，不恢复旧版。

## 显式诊断用途

用户授权的短诊断使用独立的`diagnostic_only`合同，不授予数值、MTS完整资格或科学资格。
必须先审查当前GUI构建的全部11项结构检查、时序、布线、DRC及导出SHA，并在软件包中携带
与固件SHA匹配的`config/diagnostic-review.json`。新固件不得继承原固件的MTS资格或校准基线。

每块板先针对新SHA完成外部10MHz的短discovery/fixed各6次（RFDC、overlay、LMK各2次），
由标准finalizer写入`external_10mhz=commissioning`；板载参考仍为`pending`。
多板可在同一阶段并行，任一失败不提交后续阶段。安装时必须显式传入：

```bash
install-on-board.sh STAGED_CURRENT --diagnostic
```

安装器校验物理审查、SHA、明确诊断范围及新短MTS证据；Agent单独验证完整campaign合同。
API公开`diagnostic_only=true`，CONFIGURE仍须显式`allow_mts_commissioning=true`，且只允许已有短证据的外部参考。
普通发布入口继续要求完整资格，不能将诊断固件作为已验收版本安装。
