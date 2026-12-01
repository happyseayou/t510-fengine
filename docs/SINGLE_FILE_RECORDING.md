# 单文件观测归档

8小时入口：`scripts/t510_independent_tracking_experiment.py --prepare-rate 320 --continuous-seconds 28800 --single-file`，另需`--output`及前一源／接收会话ID用于安全交接。

保持500 ms积分、4096 bin和36项整数相关；目标固定为新建源的正确目标。完整队列覆盖配置、校时、持续录制、自然封存、主动停止源和接收、标准整数复读、单文件合并。失败保留证据，不重启或自动回退。

录制期间继续使用经过验证的逐秒临时HDF5。完成后，采集机上的`/opt/xengine/tools/t510_consolidate_recording.py`创建`observation.h5.partial`，复制每个源文件的组、数据集及属性；逐项比较后关闭、同步、重新打开并再次比较，计算全文件SHA256，最后改名`observation.h5`。只有完整校验成功且回执落盘后，才删除本次manifest列出的临时HDF5。历史观测不受影响；失败不删除源文件。

最终单个科学文件使用`xengine.single-file.v1`结构：

- `/blocks/000000/native`等：各时间块的原有科学数组、有效区间及身份，不把分段补零或混合。
- `/blocks/000000/metadata_json`及可选`one_second`：原科学产品元数据及合并产品。
- `/recording/`：原设置、事件、CSV、manifest和封存结果，以字节数组嵌入，文件可独立携带原始记录。
- 根属性`complete=true`仅在全部块写入完成后设置；是否完成正式校验以外部`single-file-result.json`和SHA256为准。

保留少量JSON／日志旁文件供面板显示；科学数据只有一个HDF5。旧逐秒读取器不可直接将根目录当作`native`；使用h5py遍历`blocks`，逐块读取，避免一次加载数百GB。原manifest中的文件名在合并后对应`blocks`中的顺序；原字节文件hash仅用于合并前验证，最终文件以新SHA256为准。

320模式8小时预计约313 GB，合并期间同时保留临时分片，预检按32 MB/s加20 GiB余量检查磁盘。8小时指数据时间，初始化、停机、复读、合并及完整SHA计算另需时间。
