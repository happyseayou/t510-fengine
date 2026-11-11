# current单音科学控制合同

候选core`0x00010039`、SPEC v5/192-byte头、8192-byte IQ16载荷、16块；发布清单只描述实际已发布core38，禁止将旧bitstream重标成新身份。固定core38只用于Hub固定闭环过渡，之后仅维护current。

本轮：单FPGA／单SPARK／八路DAC→ADC，160/320MS/s，100米虚拟阵列，自然速度，220MHz主测、180/240MHz分次验证，RF中心200MHz、幅度25%、增益1、DSA0。共同宽带及真实天线资格pending。

Hub是唯一写控制者，网页／MCP共用观测、owner generation及operation身份；X受管只读，不自行启停F。请求、排队、硬件生效、SPEC/GPU实际采用、科学合格分别显示。未知写结果先回读对账。

连续补偿仍为32×2秒模型段，初始64秒，Hub每5秒检查，剩余≤32秒时追加16段；补充受数据时间截止期约束。F每谱帧按320MHz sample0推进，160/320分别8192/4096 raw ticks。源和F时间用实际映射关联；UTC展示，TAI锚定模型。模型耗尽或时间失效由硬件先撤销VALID再停止，不依赖Hub在线。

Board Agent沿用`/api/v2/correction`及`/api/v2/tracking/{load,commit,status,cancel}`。`/api/v2/source`只接受tone、中心200MHz、频点180/220/240MHz、amplitude_percent=25、接线wiring_id和expected_source_epoch；宽带／种子／旧RMS配置明确拒绝。寄存器和数值见[源合同](science_source_registers.md)。

取消回读明确显示`CANCELLED`；确认F／DAC两个执行时钟域均停止模型、F停止输出后才释放观测owner。取消未确认则保留owner和UNKNOWN事务，禁止新观测写入。旧operation重放只返回原结果，不会取消后续观测。

`/api/v2/diagnostics/timing/marker`开启／关闭非科学校时标记；随后经`timing`抓取、`timing/qualify`资格、关闭标记，再预约模型。所有写携带owner_id／owner_generation／observation_id／operation_id／expected_board_id；marker操作还检查expected_source_epoch。64位字段用十进制字符串。

校时不依赖宽带源：PRBS15相位编码单音＋两次独立CH0抓取。映射绑定固件SHA、启动身份、RFDC／采样率／IQ／频率／接线与波形身份，配置变化重新资格。仪器校准另做三个独立零几何epoch，换频点不能转移校准。

X保留全部36项×4096bin整数相关、真实有效时间区间、100ms分段及同源计划内1s合并；显示CH1相对CH0，文件V01符号相反。录制保存全部科学产品、设置／回读／事件及manifest。校时和过渡排除，科学数据不静默丢弃。

统一离线门禁为`scripts/t510_science_gate.py`，源短门禁为`scripts/t510_science_source_check.py`；完整GUI队列自动接续数字、真实XFFT／官方模型、综合、实现及bitstream。布局阶段保存完整层级／拥塞／时序报告并确认无宽带源实例，CLB推进预算85%；最终以合法路由和原时序门禁为准。

完整资格队列由Hub仓库`scripts/qualify_science.py`提供，--plan不访问硬件；186阶段、3122秒正式录制，包含160/320、三个频点、连续负对照、900秒及硬件模型到期故障。健康启动后交还控制；失败保留，无自动回退。人工复现和独立复读后才完成本轮。

软件迁移与core38固定闭环通过`scripts/t510_science_software_queue.py`作为完整失败即停任务提交；该队列可按标准CONFIGURE重新装载同一已发布core38，不发布core39。`/api/v2/science/status`在一个独占helper中获取状态／补偿／模型／源，Hub维护周期内部复用本次硬件快照。
