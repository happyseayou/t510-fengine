# 单板固定延迟与相位补偿

current 源码硬件身份为 `0x0001003a`，使用SPEC v6。本功能的数字验证、Vivado 构建和上板验收是三道独立门禁。
当前已通过的工作点与限制见[Stage 37b](../reports/stages/37b_00_status.md)；本说明中的操作示例不单独构成资格证明。

## 数据流与符号

先看[补偿实验交互示意图](figures/correction_experiment.html)（[静态图片](figures/correction_experiment.png)）：当前单音实验验证设置引起的相位变化；例如先记零补偿基线，再设 +90°，应在基线上增加约90°。实际对齐时根据原有差异选择反向补偿。示意图只做理论计算，不访问板端。

```text
ADC → 160/320采样率选择 ┬→ TIME（输入参考，原格式）
                      └→ SPEC粗延迟 → 8-tap PFB/FFT → 复数旋转 → SPEC v6
```

每路总延迟为有效样本单位的有符号 Q16.16，范围 ±4095 样本。最近整数拆成粗延迟和残余细延迟，
中点远离零。例如 +0.5 样本拆为粗 +1、细 −0.5；−0.5 拆为粗 −1、细 +0.5。
320 模式步长3.125 ns，160 模式6.25 ns；细延迟量化步长分别约47.7 fs、95.4 fs。
硬件每路缓存16384复样本，公共等待4100样本，实际读取位置为 `当前输入 − 4100 − 粗延迟`。
正延迟读取更早样本，负延迟在公共等待范围内读取更晚样本。公共等待不计入请求补偿量。
TIME 不经过此缓存。sample0 始终采用320 MS/s tick，并代表共同逻辑参考时间。

相位在基带0 Hz，也就是当前 RF 中心定义。对带符号 bin `k`，细延迟旋转为
`exp(j*(phase − 2π*k*fine_samples/4096))`；系数是18-bit有符号、16位小数。
正相位增加该输入相位。bin 0..2047 是非负频率，2048..4095 对应 −2048..−1。
粗、细延迟合起来在基带频率 f 产生 `−360*f*delay_seconds` 度；相位参数独立相加。
零补偿系数 `(65536,0)` 保证 IQ16 位精确。非零旋转全精度乘加、对称舍入、饱和输出，饱和分量逐 ADC 计数。

系数双bank仍为每路实部/虚部各8192×18位。RTL使用`cascade_height=1`限制专用BRAM深度级联，避免跨时钟区域级联的CASC-31错误；读写时序与旋转流水线不变。综合门禁按实际读写位宽和深度核对全部16张表，每张必须完整提供147456个有效数据位且无专用级联；物理块数另行报告。当前每张表为4块8192×4的RAMB36和1块8192×2的RAMB18，共72个BRAM36等效块。x4/x2模式不使用奇偶位，不能用标称36/18 Kbit容量代替有效数据容量。属性与存储配置见[AMD CASCADE_HEIGHT说明](https://docs.amd.com/r/2022.1-English/ug912-vivado-properties/CASCADE_HEIGHT)及[UG573 Block RAM Summary](https://docs.amd.com/r/en-US/ug573-ultrascale-memory-resources/Block-RAM-Summary)。

自有异步FIFO（接收/输出CDC及TIME/SPEC包FIFO）统一使用`CASCADE_HEIGHT=1`；XPM的0表示由工具自动选择，并非禁用级联，见[AMD XPM_FIFO_ASYNC参数说明](https://docs.amd.com/r/2022.1-English/ug974-vivado-ultrascale-libraries/XPM_FIFO_ASYNC)。FIFO深度、读延迟及吞吐保持原值。综合检查实际FIFO RAM不得使用专用级联；布局、布线及bitstream前均执行未豁免的CASC-31检查，失败保存现场并停止。PFB内部合法级联仍受相同物理检查约束，资源预算与时序约束不放宽。

校时抓取保持`T510_TIMING_CAPTURE_V1`：DAC端保存的是格式化后实际送出的AXIS字，ADC端保存返回的AXIS字，均按低16位/高16位两个分量读取。估计器直接相关这两个抓取坐标系，不能只对DAC一侧再做mode2的Q反相/移位。该坐标系仅用于慢模型时刻校准，不改变RF/bin或可见度相位约定。`T510_TIME_MAPPING_V3`记录`correlation_basis=dac_post_formatter_adc_axis_iq16_v1`并参与映射SHA/身份；旧估计约定的映射必须重新资格。峰值≥0.90、远旁峰比≥2、两次偏移差≤0.25原始样本及不确定度≤4 tick门限保持不变。

本固定补偿接口只处理固定参数。连续几何模型由Hub计算，通过[独立模型接口](independent_control.md)装载；
固定接口不执行多板同步提交、变化率或预约补偿。

## API 与事务

Board Agent：`GET /api/v2/correction` 和 `POST /api/v2/correction`。
Python：`FEngineController.read_correction()` / `apply_correction(request)`。
CLI：`scripts/t510_agent_client.py correction` / `correction-set request.json`。

```json
{
  "expected_board_id": 1,
  "expected_correction_id": "0",
  "model_tag": "1001",
  "channels": [{"adc": 1, "delay_ns": 0, "phase_deg": 90}]
}
```

编号和tag用十进制uint64字符串，避免浏览器浮点整数精度损失。允许1～8路部分更新；未列出的输入及未列出的字段保留原值。
phase_deg 范围 −180..180，delay_ns 按实际采样率限制。整批一次提交，必须用最新编号；未完成事务拒绝下一次提交。
请求不支持 rates、预约时间或未知字段。

主机先生成65536个系数word，按 ADC→bin→实/虚顺序写 inactive bank。硬件校验完整数量、表 CRC、范围及预期编号后才提交。
跨时钟请求期间 shadow 参数保持稳定，在4096样本边界切换。PFB八帧历史中混有两种模型则标记 TRANSITION；
启动缺历史则标记 HISTORY_SHORT。过渡包继续发送；有效统计排除这些包。

回读区分 `committed` 与 `output_applied`：PENDING 是硬件已提交，APPLIED 是 FFT 首个完整新模型输出已确认。
`effective_sample0` 为第一帧完整使用新参数的逻辑参考时间。接收面板另外显示实际收到的编号，网络缓冲可能使它稍晚。
回读含量化实际值、粗/细拆分、配置 CRC/SHA256 身份、系数表 CRC、错误和饱和计数。
寄存器 E500..E5ff 的精确偏移在 `python/t510_correction.py`，计数使用跨时钟快照。

完整 CONFIGURE 重新下载并恢复全零；无事务进行时普通 STOP/START 保留模型和系数。
Agent 每次结合硬件和 `/run/t510-correction.json` 对账；中断后若不能证明一致则进入 FAULT，需完整 CONFIGURE。
调参本身不配置 RFDC/LMK/MTS，不重置 DAC 相位。请求值与回读值分别记录。

## 接收面板

先更新接收机，再更新板端。启动参数 `--board-agent-url http://板地址:8010` 配置控制目标；
接收机提供同源 `/api/correction` 代理，HTTP工作线程负责控制，不在包接收线程中访问硬件。
面板串行执行自动硬件读取与按钮操作；明确未执行的 `HARDWARE_BUSY` 使用有限退避，超时或结果不明的写请求不会自动重发。
后台暂忙只显示等待状态，读取恢复后清除对应提示；原始错误与操作响应仍保存在实验记录中。
接收机首页与 `/correction` 是固定补偿实验工作台；`/preview` 保留频谱、波形等预览。
主界面只调整所选目标输入，包含两秒基线、延迟/相位输入、快捷填入及单独的应用按钮。快捷键只填参数，不直接修改硬件。
八路独立设置和整批原子应用、全部归零、CRC与sample0等明细放在展开区。
默认 CH1 相对 CH0，可选任意两路和最多8个bin。相位来自真实 `目标 × conj(参考)`，不是显示偏置。
100 ms统计包含相对/展开相位、相量、归一化相干幅度、功率和邻近bin估计的单音SNR；横轴使用数据时间。
FFT时间栅格由实际 `sample0` 序列确定，不假定首帧为4096样本的整数倍；START后须重新回读首次有效输出的生效时间。
图表默认显示距最新数据的最近30秒，支持60秒及展开相位；使用真实sample0差值，不从全局时间0画起。
基线、理论相位与模型切换以参考线标出，实测曲线仍是原始相对相位，不减去显示偏置。
理论变化、两秒实测变化、圆周误差和功率变化并列显示；当前模型缺少连续有效数据时显示等待，不沿用旧模型的合格结论。
输入框的预计变化与已应用参数的理论值分开显示。邻近多个强信号会影响SNR估计，应使用独立单音环境。

正式 TIME、自相关、互相关或频谱稳定性测量进行时，面板代理拒绝调参；外部客户端改变模型会使正式 SPEC 测量报告身份变化。
实验记录保存实际请求、回读、baseline事件与测量行，提供JSON和CSV导出。记录队列溢出或写盘错误会显示，验收不能忽略。
“记录测量基线”取至少两秒同一模型的连续有效数据，按有效帧数平均复互相关；不修改图上的真实相位。
短记录、丢帧、模型混合、低SNR或不稳定基线不能用于验收。后续每个独立两秒窗口自动记录理论变化、实测变化和圆周误差。
JSON和CSV均包含比较结果、基线身份与实际硬件回读；CSV还保留原始100 ms测量行。

面板的相位误差是“当前实测相位 − 历史基线相位 − 理论补偿变化”的圆周差，包含基线记录后两路链路自身的漂移与测量噪声，不能直接当作纯数字旋转器误差。
固定补偿没有相位累加或自动漂移跟踪。阶跃准确度宜用短间隔的0→补偿→0比较；长期稳定性保持同一基线另行观察，不通过自动刷新基线消除误差。

## 可复现实验

接线 DAC0→ADC0、DAC1→ADC1。先跑数字序列验证，单音相位不能证明整数样本对应关系。
默认板载TCXO，RF中心200 MHz，320 SPEC_ONLY，DAC0/1均220 MHz、25%，其余DAC静音，TIME/SPEC增益1、DSA0 dB。
每个采样率开始时，使用 `clock_preserving` 配置沿用已资格的LMK时钟、重新加载同一current固件，再设置DAC。
这与标准五模式资格流程一致，执行前必须通过实际时钟身份和PLL锁定检查；阶跃期间仅修改ADC1补偿。

先记录两秒全零基线，点击“记录基线”；逐项应用下表，每次等待硬件和接收模型均生效后记录两秒，重复三次。

| ADC1操作 | CH1相对CH0基线变化（20 MHz基带） |
| --- | ---: |
| 相位 +90° | +90° |
| 相位 −90° | −90° |
| 延迟 +3.125 ns、相位0° | −22.5° |
| 延迟 −3.125 ns、相位0° | +22.5° |
| 延迟 +1 ns、相位0° | −7.2° |
| 全部归零 | 回到基线 |

160模式重新取得零基线，单样本改6.25 ns，对应−45°；+1 ns仍为−7.2°。
理论值按实际DAC频率、RF中心和量化补偿计算，测量比较圆周相位差。
验收要求SNR≥30 dB、相位变化误差≤1°、稳定功率变化≤0.2 dB，gap/drop和新增饱和均为0。
基线不稳定则报告条件不成立。

接收机发布并确认服务正常后，可一次提交板载TCXO标准资格和自动单音验收：

```bash
PYNQ_SUDO_PASSWORD=xilinx python3 scripts/t510_correction_qualification.py \
  --digital-results <完整数字验证目录>/results.json \
  --evidence <新的证据目录> --queue-id <唯一任务名>
```

先加 `--plan` 只检查包、数字证明和完整执行计划。实际队列自动执行MTS discovery/fixed各40轮、
current安装、五种合法模式各60秒门禁，然后执行320/160两组补偿阶跃；任一步失败即停并保留现场。
健康启动后交还控制，不重复提交。主状态在证据目录 `queue-state.json`，各阶段证据在 `qualification/` 和 `tone/`。
自动PASS仍需完成面板手动操作验收；外部参考未接线时继续pending。
安装或后续门禁失败时，保留原队列目录；修复后可用新的证据目录，加
`--reuse-discovery <原目录>/qualification/mts_discovery.json --reuse-fixed <原目录>/qualification/mts_fixed.json`。
只复用同一core、bitstream SHA和时钟参考下完整40/40且fixed可重复性通过的证明，后续步骤仍自动接续。
pending参考只声明状态，不携带旧目标延迟或campaign结果；发布前校验会拒绝这类矛盾配置。

自动脚本使用面板相同API，一次运行完整320→160、每项三次队列，逐阶段失败即停止并保留现场：

```bash
python3 scripts/t510_correction_verify.py --plan
python3 scripts/t510_correction_verify.py \
  --configure config/t510/configure_320_time_only.example.json \
  --digital-results build/correction-rtl/results.json \
  --agent-url http://192.168.100.117:8010 \
  --receiver-url http://192.168.100.162:8089 \
  --output build/correction-acceptance
```

按实际接收机端口调整 URL。模板提供网络端点，脚本覆盖板号、时钟、采样率、中心和SPEC路由启用。
输出 `queue-state.json`、`api.jsonl`、完整接收实验JSON和 `results.csv`。
外部参考接线不可用时保持pending，不复用历史资格。长任务提交和交还规则见[AGENTS.md](../AGENTS.md)。

## 开发验证与发布门禁

`python3 -m unittest discover -s tests`、两个 Rust crate 的 `cargo test` 验证定点模型、协议、事务和接收统计。
`scripts/t510_correction_rtl_check.py` 验证样本环形缓存、正负端点、回绕、背压、160时间、寄存器CRC拒绝和旋转定点。
真实XFFT用例及官方位精确模型通过后，才通过已attach GUI武装完整综合→实现→bitstream链；
不得降低吞吐、改变时序约束规避新增路径时序。GUI完成经用户确认后检查报告，再导出、更新实际SHA并发布。
接收机先发布，随后板端，执行板载TCXO完整标准资格及本项单音验收。
本项交付完成要求数字样本检查和手动、自动上板阶跃都可复现；未执行项必须标记pending。

真实IP及固件使用同一GUI中的完整自动队列：`scripts/t510_correction_verified_build.tcl`。
它核验完整数字回归及源码SHA，再通过 `t510_correction_real_ip_check.py` 执行指定真实IP范围，
随后自动综合→实现→bitstream。所有真实IP用例均为八路、两帧、4096 bin，并与官方模型逐项核对。
仿真只运行HDL模拟器；综合、实现和bitstream均由该GUI发起。任一步失败即停，保留现场；
最终产物停在待审阅状态，不自动导出或发布。队列状态为证据目录的 `state.txt`，真实IP状态在 `real-ip/queue-state.json`。

时序修复后的粗延迟采用提前解码的整数延迟/环形地址、32位借位分级时间运算和两项输出缓冲，
隔离下游 READY 的组合路径。32个环形子bank使用UltraRAM，读取后单独寄存再选择样本；
PFB 每个历史RAM具有本地读控制/地址，写地址、数据和使能经过一拍寄存。
PFB按实际RAM读命令累计可覆盖位置数，缓存帧首/帧尾判断，避免大位宽入口的使能经过样本索引比较。
旋转器分为输入、系数读取、操作数、乘积、复数和、舍入、输出七拍，保持每拍八个复数吞吐；
逐路饱和计数在对应输出后一拍累计。模型/time/bin/last与有效数据经过相同流水线，clear清空有效位。
SPEC末拍仅10个字节有效，其余未置TKEEP的字节不要求清零；包内所有有效字节保持相同合同。
这些寄存只改变处理流水线时延，公共4100样本等待、补偿量、逻辑sample0和吞吐合同保持原定义。
修改RTL后，可给GUI队列 `start` 的第六个参数传1，自动先跑新的完整数字回归，再接真实IP和构建；
此模式不复用旧源码的数字证明。完整队列当前包含10项数字检查（含新增启动历史/时间进位/停启保参用例）。

真实IP分两档，不能混用证明：

- `--profile iteration`（默认）：一组混合增益/模型0→+90°切换，同时覆盖零补偿旁路和新模型；供时序迭代，结果明确标记 `release_qualified=false`。
- `--profile qualification`：另加全路增益1/零补偿组，作为正式发布数值资格。GUI `start` 的第七个参数选择该档；不传则为iteration。

两档默认仅在复位保持低的系数装载期间暂停厂商FFT仿真时钟；配置写入仍逐字执行。
暂停/恢复都在下降沿进行，暂停前和恢复后至少各16个有效复位时钟，配置和数据阶段使用连续真实时钟。
断言拒绝非法暂停、过早释放复位；日志记录暂停/活动周期数。`--reset-clock continuous` 保留连续时钟对照。
宏 `T510_SIM_FAST_IP_CLOCK` 仅由真实IP仿真编译启用，硬件构建不定义它；不改变硬件时钟和数据路径。

发布前必须用 `--status <真实IP证据目录> --profile qualification` 验证返回PASS；iteration证据会被拒绝，
构建完成仍停在待审阅状态。大规模边界与协议检查保留在完整数字回归，不以快速档替代正式资格。
`scripts/t510_correction_sim_benchmark.py` 一次性提交时钟保护短测→完整数字回归→优化后的真实IP→官方模型→
原输入/输出文件逐字节比较→耗时报告，任一步失败即停。该工具只仿真，不提交固件构建或发布。
