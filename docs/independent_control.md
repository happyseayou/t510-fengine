# 独立源与接收控制：current接线合同

当前源码目标为 core3b、[SPEC8](t510_udp_payload_v2.md#spec8)。新版 Agent 仅控制 core3b。硬件构建与资格待验证。

历史 core3a 的验证记录如下。完整数据链、两组真实FFT／官方模型、GUI物理构建和导出已通过，
v6元数据、不可变时间映射和按数据时间选择的源身份已接入；TCXO标准资格、160／320生命周期及220 MHz五状态定量验证已通过，320人工现象核验完成。2026-12-01完成320 MS/s八小时录制与整数复读；具体边界见[当前状态](../reports/stages/science_00_status.md)，不以传输通过替代其他工作点的科学资格。


## 控制与时间

- `independent_control_plane`是主顶层实际使用的控制外设，接收和源各有32槽、80-word模型队列。
  接收只驱动ADC域的F模型执行器，源只驱动DAC域执行器；各自的取消和复位均不触碰另一队列。
- 两个执行器使用绝对320 MHz采样时基。板级ADC适配器启用`CONTINUOUS_TIME=1`，
  将物理时间与有效样本统计分开：ADC无效或接收闲置时，物理时间仍每拍增加4 tick。
  普通接收启停不复位板级ADC／DAC时基；完整硬件复位仍需重新校准时间映射。
- 外部接收不依赖DAC就绪、校时标记或源模型期限；显式选择DAC环回后才使用源质量约束。
  PL时钟复位释放、PLL状态、PPS出现和UTC秒编号分别验证，不能互相替代。

## 寄存器

| 窗口 | 内容 |
|---|---|
| `0xe600–0xe6ff` | 接收独立模型队列；magic `0x464d4432` |
| `0xe700–0xe7ff` | 原单音源配置／诊断邮箱，执行器启用绝对时间模式 |
| `0xe800–0xe8ff` | 原DAC／ADC诊断抓取 |
| `0xe900–0xe9ff` | 独立PPS捕获；magic `0x50505332` |
| `0xea00–0xeaff` | 接收输入绑定；magic `0x494e5032` |
| `0xeb00–0xebff` | 不可变接收／天空时间绑定；magic `0x54494d32` |
| `0xec00–0xecff` | 源独立模型队列；magic `0x534d4432` |

队列的80-word描述符及CRC沿用`python/t510_session.py`。接收会话身份、时间映射身份与
源epoch是不同字段；旧执行器端口名称不是SPEC字段含义，后续必须按v6合同翻译。

输入绑定窗口：`+0x00`请求标志（bit0为DAC环回，bit1为要求PPS）；`+0x04`错误计数；
`+0x08`ADC域实际应用的标志；`+0x0c`允许配置；`+0x24`magic。
只有空且未激活的接收队列允许更改，确认跨时钟回读一致后才可装载和提交模型。

PPS窗口：`+0x04`写1请求原子快照；`+0x00`依次为busy、快照有效、PPS近期有效、参考状态；
`+0x08/0x0c`采样时间；`+0x10/0x14`脉冲序号；`+0x18`量化不确定度；
`+0x1c`时基频率；`+0x20`错误计数；`+0x24`magic；`+0x28/0x2c`快照时当前ADC计数。
快照请求的本机时间范围不是PPS边沿范围；还需连续读取并围住实际序号变化、结合网络时钟资料
建立UTC秒编号，才能运行`python/t510_time_contract.py`的资格检查。

## API与验证

独立运动源另宣告 `config/contracts/source-clock-v1.json`。`source/prepare` 可提供
`clock_domain=dac_native`、`sky_time_mapping_id`、`first_reference_sample0`；描述符使用 DAC 原生计数器。
此路径不读取 ADC、PPS 或物理环回证明。现有 FPGA 仿射调度窗口装载恒等坐标，不能解释成测得零线缆延迟。
原生坐标回执独立存入 `source_clock`，保留 `physical_mapping_id=null`、`loopback_calibrated=false`。
原有显式物理校时 prepare 合同仍检查真实链路；校准失败不会使独立 DAC 运动依赖 ADC 信号。

`GET/POST /api/v2/receiver/configuration`读取／配置输入；写请求使用独立队列原有的
owner、operation和session信封，附加`input_kind`与`time_kind`。写入前保存事务意图，
返回前检查ADC域实际标志；未知结果先对账，不能重发。
`GET /api/v2/time/pps`返回硬件时间戳、序号及本机快照时段，明确不宣称UTC资格。

接收配置还必须提供`time_mapping`（mapping_id、anchor_sample0、anchor_tai_seconds、
anchor_tai_fraction_ns，均为十进制字符串）及`source_session_id`（外部输入为null）。
当前Agent只接受relative／simulated；真实TAI在板端PPS资格流程完成前明确拒绝。
EB窗口`+0x10..0x44`为七个u64的shadow：接收会话、天空时间映射、样本锚点、TAI秒、
纳秒余数、时间标志、绑定源epoch；`+4`写1原子应用，写2撤销有效性；`+0`为busy／valid，
`+8`为错误数，`+0x80..0xb4`为跨时钟确认后的实际值。运行中的绑定不可修改。

`GET/POST /api/v2/source/configuration`独立读取／配置单音源，显式分配新source session，
不复位接收时基。`POST /api/v2/source/prepare`单独预约未来起点，随后才提交源模型队列。
源cancel之后的reset还会明确关闭源发生器并核对回执，防止清除失效标志后重新输出校时单音；接收reset不触碰源。
源的物理DAC→ADC映射使用旧`SRC+0x30/0x34`，天空时间映射使用`SRC+0xf8/0xfc`；
prepare必须同时提供`physical_mapping_id`、`sky_time_mapping_id`和`first_reference_sample0`。
必须具备匹配实际接线／固件／启动身份的校时记录、连续计数证明、32段初始模型和至少一秒数据时间余量。

源描述符历史由独立32项日历保留，按延迟后样本的逻辑时间选择，不用“当前源模型”冒充历史。
日历预装只代表已接收，还须DAC实际执行回执覆盖该段，才允许源VALID。
DAC执行状态经握手快照跨时钟；时钟停顿会粘滞撤销源有效性，恢复时钟本身不能清除故障，
需要显式新源epoch。外部输入不受源故障影响，包中源身份／时间区间置零。
v6新增512位字段沿粗延迟、两处描述符FIFO、PFB窗口、FFT及旋转器传递。
PFB比较接收／时间上下文，正常源续段不无条件制造八帧无效；接收上下文切换会排除混合窗口。

集成门禁使用通用入口：

```bash
python3 scripts/t510_independent_rtl_check.py --suite integration --output <新的证据目录>
```

`--suite all`提交完整失败即停队列：基础控制、逐谱质量、SPEC8 包头、两种宽度描述符FIFO、
原子时间绑定、源历史与实际执行回执、PFB窗口和端到端元数据传输、核心主顶层展开。
PFB传输测试显式使用零滤波器及快速FFT替身，只证明数据与身份对齐；
不代替官方FFT数值模型、布线时序或实机资格。源码SHA与每步进度、日志在指定证据目录保存。

新固件的静态传输资格也必须显式配置输入及时间绑定。通用发布资格入口为core3b建立
external／relative绑定，确认ADC域实际应用后cancel/reset临时空模型队列以释放控制者，
保留独立时间绑定再执行标准START/STOP；不装载几何或源模型，也不宣称UTC、DAC环回或科学资格通过。

## Board Agent 运行记录与容量

板端 `/run` 只在同一次 Linux 启动内有效。Agent 和 worker 重启可读原状态，板卡重启后必须核对 boot ID、
硬件身份与控制权。对账始终使用原 UUID 和请求摘要。未决操作不得重放。

- `GET /api/v2/model-maintenance/{kind}/status` 的 `runtime_storage` 报告剩余字节、预留状态和回执窗口。
  普通控制在空闲空间低于 32 MiB 时限制新工作。续填和受控停止分别预留 2 MiB、8 MiB，
  按需释放，后续普通控制准入时补足。若压力持续，请先核对空间与未决操作。
- 续填与 STOP 快速回执共用约 4096 条的窗口，每批最多回收 256 条。
  当前两条队列指针引用的回执、未确认和故障记录保留。只回收已完成或明确拒绝的续填，
  以及有完整控制记录的 STOP 镜像。回收前在 32 MiB 的启动期过滤器登记续填 UUID。
  过滤器可能误判，匹配时保守返回 `EXPIRED` 并禁止重复追加。查询返回 `NOT_FOUND` 或
  `EXPIRED` 均不能证明未执行。STOP 原回执仍可通过 `GET /api/v2/operations/{operation}` 查询。
- 普通控制的每份索引达到 128 条终态记录、4 MiB 证据或 1 MiB 索引时，在下次控制写入前压缩转存到
  `/var/lib/t510-agent/history-<boot_id>.sqlite`，单次启动归档上限 512 MiB。首次归档创建所需目录；已有归档索引时仅打开现存数据库，缺失时报错。提交归档后才更换索引。
  仅可能命中的 UUID 需要查询冷记录。未决记录、当前 owner、身份计数和校准绑定留在运行检查点。
  归档接近上限时应停流维护并导出证据，禁止直接删除当前启动的归档或过滤器。
- 新校时采样只保留一份数组，回执按 SHA256 验证后还原。采样目录预算 32 MiB，写前预留 2 MiB。
  满额后暂停新采样，导出时必须保留原始引用和校验信息。
- 功耗温度遥测通过 `/api/v2/telemetry/power-thermal?since_seq=N` 增量读取。
  4096 个 16 KiB 固定槽循环使用。看门狗重新启动后按新 epoch 重新取数。
  遥测丢失和状态报告写入失败分别计数，PLL 监测继续执行，过期状态仍阻止启动。
