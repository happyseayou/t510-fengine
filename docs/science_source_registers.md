# 连续单音源寄存器与时间合同

current core3a；实测范围见[当前状态](../reports/stages/37b_00_status.md)。源为`T510_TONE_SOURCE_V1`，waveform ID `0x544f4e31`。宽带源已从生产RTL与系数文件中移除，历史实现在checkpoint dd3abe7。

## E700与事务

所有偏移相对E700，要求完整32位写。控制／DAC时钟采用held-bank request/ack；写忙则拒绝。命令ACK包含提交前的原子快照，随后命令4获取实际提交后状态。

| 偏移 | 访问 | 含义 |
|---|---|---|
| 00 | RO | SRC1寄存器页身份0x53524331 |
| 04 | RW | 写独立命令；读bit0 busy、bit1 ack toggle |
| 08 | 快照 | bit0选中、1 armed、2 active、3 expired、4 time invalid、5 mapping有效、6输出有效、7历史不足、8源故障、9校时标记 |
| 0c | 快照 | 控制及源域错误 |
| 10 | shadow | bit0 enable、bit1必须0、bits3:2 IQ模式、bit4映射资格声明 |
| 14 | shadow | 复电压峰值ADU 1..8192；25%为2048，旧rms_adu字段仅兼容命名 |
| 18/1c | shadow | 非零source epoch；重新配置必须使用新epoch |
| 20/24 | shadow | 未来ADC起点 |
| 28/2c | shadow | 有符号DAC scheduling→ADC偏移 |
| 30/34 | shadow | 非零时间映射ID |
| 38 | shadow | 时间映射不确定度≤4 raw ticks |
| 3c | RW | 写shadow基带频率；读实际频率快照，signed int32：−20/+20/+40 MHz |
| 40/44/48 | RO | 标记seed32767、chip长度8 raw samples、反馈mask0x6000 |
| 50/54 | 快照 | 320MHz原始源计数，每80MHz时钟增加4 |
| 58/5c、60/64 | 快照 | 执行段及plan tag |
| 68/6c、70/74 | 快照 | 无效样本数、DAC拒收有效样本数 |
| 78/7c | RO | 输出流水40 raw ticks；waveform ID |
| 80..9c | 快照 | 八路饱和分量计数 |
| a0/a4/a8 | 快照 | 输出有效/历史/故障；输出scheduling sample0 |
| ac/b0、b4/b8、bc/c0 | 快照 | 实际DAC origin、source epoch、ADC origin |
| c4/c8、cc/d0、d4 | 快照 | 实际映射偏移、ID、不确定度 |
| d8 | 快照 | enable、IQ模式及峰值ADU |
| dc/e0 | 快照 | 实际source model ID |
| e4/e8、ec/f0、f4 | 快照 | 源无效ADC区间start/until，sticky饱和 |
| f8/fc | RW | 独立天空时间映射ID |

命令：1配置并预热、2显式禁用、4快照、8设置未来起点、16安装已资格映射、32启用PRBS15校时标记、64关闭标记。32/64只允许未armed/active的源；32撤销映射资格；64保留同一载频及epoch。标记开启时禁止预约科学启动。

## 数值、波形与时间

原始采样率固定320MS/s，每拍八路×四样本。输出channel-major，I低16、Q高16。RF中心200MHz，频点180/220/240MHz；频率和幅度改变必须创建新源epoch。IQ0为解析IQ，IQ2为I[n],−Q[n+1]，IQ3为I[n],−Q[n−1]；IQ1拒绝。

`T510_MODEL_V2`独立源描述符保持提前量Q16.48原始样本、中心相位Q0.64整周及每raw tick变化率。源计算载频＋基带提前量相位＋中心相位，逐样本执行；不再进行包络缓存或插值。delay范围±4095 raw samples，变化率绝对值≤2^34 Q48 codes/raw tick。引用时刻须等于实际装载tick；迟到、时间跳变、非法频率及宽带选择使源失效。

查表使用1024区间四分之一正弦表、18-bit/Q16系数、16-bit分数线性插值。中间乘加全精度，对称舍入，IQ16饱和计数。25%幅度的单路严格相位界（包含最终IQ16舍入）为0.021045°以内；总基线模型预算还包含两路F误差、拟合和PFB窗口演化，仍≤0.1°。

源delay/rate保护以66位补码计算同一拍四个样本的位置，再按无符号幅值比较±4095样本及原变化率边界，避免循环展开后的符号语义差异和64位中间溢出。综合前及综合后映射网表均对2169个独立整数参考用例检查，含全零、正负端点、变化率和signed-64溢出边界；映射门禁失败不进入实现。

同拍载波使用64位整周起点与单样本步进展开四个样本，独立于慢模型相位的对应展开。生产综合网表逐项核对八路、四个样本及三个频点的载波相位高四位；零模型、PRBS标记和动态模型仍通过完整IQ16波形参考检查。网表检查失败不进入实现。

Agent将配置ACK与健康预热区分：只有源epoch一致、输出有效、历史充足且无expired/time-invalid/producer-fault时才确认就绪；模型装载前再次检查。故障不重试，保存实际状态；部分装载报告实际/预期字数及CRC、错误计数和源状态，不能把未接收数据统一解释成CRC算法不一致。

`m_sample0`是scheduling时刻；10个DAC时钟后输出，不能直接解释为ADC物理时刻。实际映射为`ADC sample0 = DAC scheduling sample0 + source_to_adc_ticks`。该映射校准慢几何时刻，不能冒充RF仪器相位校准。

校时使用PRBS15，x^15+x^14+1、seed32767、8 raw samples/chip、相位0/π。两次独立4096点CH0抓取进行±512非循环相关；峰值≥0.90、远旁峰比≥2、重复性≤0.25 raw sample、不确定度≤4 ticks。校时及退出后完整数据历史不置科学VALID；背压不消耗历史恢复计数。模型到期保持科学源选中并静音，无自动旧DDS回退。
