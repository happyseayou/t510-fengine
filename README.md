# T510 F-engine

当前源码目标为 core `0x0001003b`、[SPEC8](docs/t510_udp_payload_v2.md#spec8)（256/384/640 字节头）。实物发布身份以 `current_release.json` 与实测哈希为准。
支持独立虚拟单音源、独立接收模型与时间绑定、八路粗细延迟和相位补偿，以及可对账的控制事务。
硬件使用 3.84 GS/s RFDC、12×抽取/插值、160/320 MS/s 复基带和 4096 通道 8-tap PFB。

日常操作使用 [Hub 干涉仪控制台](http://192.168.99.119/?tab=science)，
[SPARK 面板](http://192.168.100.162:8080/)提供受管数据预览。
控制与恢复见[科学控制入口](docs/science_control.md)、[独立控制合同](docs/independent_control.md)
和[控制恢复](docs/CONTROL_RECOVERY.md)。固定补偿与尺度仍见[补偿说明](docs/CORRECTION.md)
及[增益说明](docs/GAIN_CONTROL.md)。

current 身份的唯一机器可读来源是
[`config/t510/current_release.json`](config/t510/current_release.json)，catalog 只有 `fengine-current`。
Stage 37b 基本完成：160／320 生命周期、220 MHz 五状态定量验证与320模式八小时录制／整数复读已通过。
资格范围、原数据删除边界及剩余工作见[Stage 37b 状态](reports/stages/37b_00_status.md)。
当前源码完成收尾精简；本次不重新构建 FPGA 或部署软件，已有实机结论绑定精简前的交付基线。

## 稳定入口

- Python 控制：`python.t510_control.FEngineController`
- Board Agent：`rust/t510_board_agent`
- TIME/SPEC 接收机：`rust/t510_time_rx`
- current 配置与部署：`config/t510/`、`deploy/t510/`
- RTL 到 bitstream：[RTL_TO_BITSTREAM_STANDARD.md](RTL_TO_BITSTREAM_STANDARD.md)
- 上板发布与资格：[BOARD_RELEASE_QUALIFICATION_STANDARD.md](BOARD_RELEASE_QUALIFICATION_STANDARD.md)
- 标准资格入口：`scripts/t510_release_qualification.py`
- Vivado 产物目录：`build/vivado/latest`
- Vivado 导出：`scripts/t510_export_current_project.tcl`
- 导出验证：`scripts/t510_build_latest.sh`
- 板端与接收机发布：`scripts/t510_publish_board.sh`、`scripts/t510_publish_receiver.sh`
- UDP 合同：[docs/t510_udp_payload_v2.md](docs/t510_udp_payload_v2.md)
- Stage 报告索引：[reports/stages/README.md](reports/stages/README.md)

接收机测量 API 为 `/api/measure/time`、`/api/measure/autocorrelation` 和
`/api/measure/crosscorrelation`，新数据写入 `/var/lib/t510/measurements`。历史
`/var/lib/t510/stage35` 和 8035 页面原样保留。

## 仓库维护模型

RTL、Board Agent、time_rx、catalog、部署资产和 `scripts/` 根目录的标准工具始终代表
current。运行时只使用 `/opt/t510-agent/current` 和 `/opt/t510-time-rx/current`；发布
可用 `.current.next` 做交换前校验，不保存 previous/releases，也不自动恢复旧版本。

Stage 专属脚本只放在 `scripts/stage-<编号>/`。Stage 报告中长期保存实验结论；标准流程
不依赖 Stage 目录。完整强制规则见 [T510 仓库宪法](AGENTS.md)。

## 验证

```bash
python3 -m venv build/test-venv
build/test-venv/bin/python -m pip install -r requirements-test.txt
build/test-venv/bin/python -m pytest -q tests
cargo test --manifest-path rust/t510_board_agent/Cargo.toml
cargo test --manifest-path rust/t510_time_rx/Cargo.toml
python3 scripts/check_repository_hygiene.py
python3 scripts/check_markdown_links.py
```

Vivado 任务只按 [AGENTS.md](AGENTS.md) 通过已 attach 的 GUI 提交，本地回归不会启动 Vivado。

背景扣除的分析入口、模板身份与适用条件见 [复可见度背景处理标准](docs/BACKGROUND_ANALYSIS.md)。
