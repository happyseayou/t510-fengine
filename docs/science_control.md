# current 科学控制与运维入口

current 为 core `0x0001003a`、SPEC v6／256-byte 头、8192-byte IQ16载荷、16块。
唯一发布身份见[发布清单](../config/t510/current_release.json)，有效结论见[Stage 37b](../reports/stages/37b_00_status.md)。

## 日常控制

使用 [Hub 干涉仪控制台](http://192.168.99.119/?tab=science)。Hub 是唯一写控制者，
源和接收分别拥有会话、32槽模型队列及取消／复位事务；停止接收不取消源。
受管 X 面板只读。所有64位身份和时间使用十进制字符串；未知写结果先按原 operation ID 对账。
请求、硬件生效、数据采用和科学合格分别核对。

源配置使用 `/api/v2/source/configuration`，预约使用 `/api/v2/source/prepare`；
源与接收模型使用 `/api/v2/{source,receiver}/models/{load,commit,status,cancel,reset}`。
接收输入和不可变时间绑定使用 `/api/v2/receiver/configuration`。
完整接口、寄存器与生命周期见[独立控制合同](independent_control.md)。

旧联合模型的 tracking load／commit／cancel 和 `POST /api/v2/source` 已退役，
返回 `410 INTERFACE_RETIRED`，不会调用硬件。Hub维护仍使用的 `science/status`、
`GET source` 和 `tracking/status` 继续提供只读状态；后者明确返回 `UNSUPPORTED`。
`tracking/worker` 是工作进程诊断，与旧联合模型写接口无关。

## 校时与数据

单音工作点：中心200 MHz、180／220／240 MHz可选、DAC幅度25%、数字增益1、DSA 6 dB。
本轮完整实测结论限于220 MHz；换频、换接线或改变相关硬件配置需要重新验证。
校时使用PRBS15相位编码单音与两次独立CH0抓取，经过marker、capture、qualify后关闭标记。
物理DAC→ADC映射、天空时间映射和仪器相位校准分别管理；真实UTC资格尚未发布。
参数和时间约束见[单音源合同](science_source_registers.md)。

记录包含4096 bin／36项整数相关、有效时间区间、设置、事件和manifest。
500 ms是产品积分间隔，原生文件按秒封存；结束后的可选合并见[单文件归档](SINGLE_FILE_RECORDING.md)。
直接持续写单个HDF5尚未实现。旧数据格式和事务记录保留离线读取能力。

事务索引与同目录的内容寻址记录必须一起保存。请求断连不取消已接受的硬件事务，
UNKNOWN不会自动重发；控制等待边界见[控制恢复](CONTROL_RECOVERY.md)。

## 构建、发布与验证

- 硬件流程：[RTL到bitstream](../RTL_TO_BITSTREAM_STANDARD.md)。仅通过已attach的Vivado GUI提交完整链。
- 板端与接收机：[发布与资格标准](../BOARD_RELEASE_QUALIFICATION_STANDARD.md)；以通用发布脚本和参考源资格入口执行。
- 软件包：`t510_publish_board.sh --build-only`同时检查current身份和Python依赖闭包；`install-agent-software.sh`供受控维护下仅更新Agent软件，不下载固件。
- 离线控制回归：README中的Python／Rust测试；短RTL使用`t510_independent_rtl_check.py`。
- 独立跟踪定量复现：`t510_independent_tracking_experiment.py`，支持两种采样率与有限时长录制；不自动发布组件。
- 长任务登记与交还控制规则：[任务页接入](TASK_MONITOR.md)及[仓库宪法](../AGENTS.md)。

已结束的迁移、事故修复、三组件交付和重复资格包装队列从工作树删除。
历史任务结果仅作为证据读取，不再提供专用恢复入口；新工作使用current标准入口和新证据目录。
