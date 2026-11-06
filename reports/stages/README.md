# T510 阶段报告

这里索引仍在活动维护范围内的 Stage 35 有效报告、Stage 36、Stage 37 报告及 Stage 37a、37b 实施状态。
Stage 00–33 已移入 [`archive/00-33/`](archive/00-33/)，Stage 34 已移入
[`archive/34/`](archive/34/)，Stage 35 的 09–11 与原总研究计划已移入
[`archive/35/`](archive/35/)。`reports/arch/` 是硬件架构资料，不属于 Stage 报告归档。

当前工作为 **Stage 37b：单FPGA、单SPARK八路F–X联测**，见[当前状态](37b_00_status.md)，已完成设计审查与只读就绪检查，尚未开始本阶段采集。
current硬件身份为 `0x00010038`，构建、板载TCXO资格及36项自动补偿验收已通过；37a用户已确认人工核对，完整手动矩阵留存证据仍在[原状态报告](37a_00_status.md)跟踪。按用户新增路线，37b先于Stage38冷热源标定。
Stage 37 的 `0x00010037` 发布和验收保留为历史证据，不作为新版本资格证明。

## Stage 35

- [35 current 前硬件基线](35_v34_baseline.md)
- [35 分步执行索引](35_00_execution_index.md)
- [35-01 设计审查](35_01_s0_design_review.md)
- [35-02 累加器与 writer](35_02_s0_fullband_accumulator_implementation.md)
- [35-03 replay 验证](35_03_s0_replay_validation.md)
- [35-04 60 秒烟雾采集](35_04_s0_60s_smoke.md)
- [35-05 TIME ADU 控制](35_05_s1_time_adu_control.md)
- [35-06 50 Ω SPEC 基线](35_06_s2_50ohm_spec_baseline.md)
- [35-07 自相关分析](35_07_autocorrelation_analysis.md)
- [35-08 HTML 科学报告](35_08_self_contained_html_report.md)
- [35-12 28 基线干涉测量](35_12_s5_interferometry.md)

## Stage 36

状态：已收尾，科学限制如实保留。先读[收尾与交接](36_28_closeout.md)。

- [36-29 主报告背景扣除审计](36_29_main_report_background_audit.md)

- [36 执行索引](36_00_execution_index.md)
- [36-01 Stage 35 经验审计](36_01_stage35_lessons_audit.md)
- [36-02 科学复评与 8036 交付](36_02_science_evaluation.md)
- [36-25 OCB2受控诊断](36_25_ocb2_controlled_experiment.md)
- [36-26 OCB2复矢量与频带分析](36_26_ocb2_vector_analysis.md)
- [36-27 标准背景处理接入与验收](36_27_background_standard_acceptance.md)

## 历史归档

- [Stage 00–33](archive/00-33/)
- [Stage 34](archive/34/)
- [Stage 35 的 09–11 与研究计划](archive/35/)

强制长任务和 Vivado 规则见 [AGENTS.md](../../AGENTS.md)。

## Stage 37

- [37-05 验收与交接](37_05_acceptance.md)
- [37-00 实施与资格执行索引](37_00_execution_index.md)
- [37-01 八路 50 Ω 倍率—ADU 实测](37_01_adu_measurement.md)
- [37-02 DSA 各档 50 Ω 噪声基准](37_02_dsa_noise_baseline.md)
- [37-04 八路 DSA 受控单音](37_04_dsa_tone_per_adc.md)

## Stage 37a

- [固定补偿实现与验证状态](37a_00_status.md)

## Stage 37b

- [单FPGA、单SPARK八路F–X联测](37b_00_status.md)
