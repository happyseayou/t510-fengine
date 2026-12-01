# 每观测、每节点的科学文件

current 统一直接写 `xengine.node-observation.v1`。每个参与 X 节点写自己的
`<measurement-root>/<observation_id>/<node_id>.h5.partial`，完成持久封存后改名为 `.h5`。
节点间不共享 writer，不在结束后合并，不删除临时分片；旧逐秒文件、
`xengine.single-file.v1`、`xengine.observation.v1` 只读保留。

每个文件自包含：

- `/observation/contract`：完整观测、拓扑、每板本地到共同时间映射、数据来源、节点分工和科学元数据。
- `/axes/inputs`、`baseline_pairs`、`raw_bin_index`、`frequency_hz`：输入/极化、基线与选中频段；频率按有符号 FFT 频率排序。
- `/time/`：精确数据时间和积分桶，不能用主机墙钟替代。
- `/visibility/sum`、`valid_count`、`flags`：有符号64位复数整数和、每频点每基线有效数与质量标志。
- `/provenance/`：精确 valid-runs、每板实际执行身份与本地时间；不是只有桶中点。
- `/events/`：请求、批准、执行绑定、启停证据；`/integrity/` 保存逐行内容hash与整文件封存hash。

`complete` 表示本节点覆盖了请求的数据时间，不代表采集或科学合格。
`acquisition_result` 明确区分 PASS / FAIL / ABORTED；文件本身的
`science_qualification` 为 `not_assessed`。模拟器、回放、真实硬件保存在 `data_origin`，
模型预测不能被标为真实测量。当前真实多板共同时间仍未资格。

独立读取使用 Center-HUB 的 `science.product_store.node_observations(paths)` 或
`science.independent_review.review_node_observations(paths)`：逐块检查轴、精确整数界限、
valid-runs、内容hash和封存，再核对节点集合恰好覆盖 `selected_blocks`。缺节点明确为
INCOMPLETE，不能用已有节点覆盖时间完整来代替整个观测完整。

原 `scripts/t510_consolidate_recording.py` 不再允许合并或删除；仅
`--verify-only <历史目录>` 做只读文件hash检查。正式科学资格仍需要独立天文oracle与
匹配的观测、源epoch、时间映射、仪器校准证据，文件完整性通过不自动升级为科学通过。

标准录制器 `scripts/t510_node_experiment.py` 支持配置 `storage_mode: "node-local"`，
并显式指定 `local_node_id` 与该节点的 `local_hostname`、规范绝对 `measurement_root`。
在节点本机运行时直接复核封存原文件，拒绝主机／节点身份不符、目录外路径和符号链接；
不会 SCP 或复制原 HDF5。`archive-index.json` 仅记录原文件位置及停机证据。

最后一段可显式传入 `--stop-after`：封存并保存 source／receiver／模型证据后，
先停止 receiver、确认所有 writer 排空，再停止独立 source 并核对各板实际 DAC 禁用回执，
之后才执行文件及科学复核。默认保留源和接收会话，供独立校准与冒烟等连续阶段使用。
Hub 统一观测队列使用 `--stop-source-on-complete` 为末段启用这一行为。
