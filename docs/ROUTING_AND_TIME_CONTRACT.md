# SPEC 路由与共同时间证据

本轮只改 Board Agent 软件合同；不改 RTL、bitstream、板卡地址、MTU 或操作系统路由。
current core3a 继续发送全部 16 个 SPEC 块，X-engine 按配置选择处理频段。禁用端点或
route 会使 RTL 报 route error / dropped，不能把这些计数解释为正常选频，也不能清除
计数或修改健康门槛来制造合格。

`GET /api/v2/routing` 返回 `t510.routing.v1`：实际 board_id、板级 source IP/MAC/port、
endpoint 8..23、16 项 SPEC block → endpoint 表及能力。TIME 端点不属于此写接口。

`POST /api/v2/routing` body 为：

```json
{
  "expected_board_id": 1,
  "receiver_stream_accepting": false,
  "endpoints": [
    {
      "endpoint_id": 8,
      "stream": "SPEC",
      "enabled": true,
      "destination_ip": "192.168.100.162",
      "destination_mac": "02:00:00:00:00:02",
      "source_port": 4100,
      "destination_port": 20008
    }
  ]
}
```

示例省略另外 15 项；真实请求必须恰好给全 endpoint 8..23，全部 enabled=true。
目的端口可不连续；多个端点可以分配至多个节点。必须携带四个
`X-Science-Owner/Generation/Observation/Operation` 头，与独立源和接收的控制者一致。
`receiver_stream_accepting=false` 是 Hub 对 X 已停接收的声明；F 独立核对本板停流、
CONTROL 未启动、未预约同步、receiver 队列未 active/armed/publishing。

整个动作处于现有独占硬件锁内，先持久写 intent，再写端点并逐项读回。源可以继续运行；
源 epoch、物理/sky 映射、源起点、接收时间上下文和板级网络源的前后证据必须完全一致。
成功回执包含 `preserved_identity.before/after`，但不等于科学合格。失败不回滚。
不明结果先读 `GET /api/v2/operations/{operation}`；DONE 返回原不可变回执，不重写；
UNKNOWN 禁止重放，保留现场供对账与受控停止。

`GET /api/v2/time/evidence` 返回 `t510.time-evidence.v1`。当前恒为 UNQUALIFIED，
`real_utc_qualified=false`、`real_multiboard_qualified=false`、`common_time_proof=null`。
其 PPS 快照和配置时间映射是原始证据，不能证明 UTC 秒标签或板间偏移上界。
真实多板观测必须由 Hub 据此拒绝；本轮无硬件共同时间资格。

独立 `source/prepare` 回执保留已有检查的 `counter_continuity`：资格时和准备时的
有界单调时钟窗口、DAC 原始计数及其差量。该证据与两次原始 DAC/ADC timing capture、
物理映射资格和 prepare 的实际 adc/dac origin 一起归档，供离线复核慢模型时间连续性。
这不会转移 RF 相位校准，也不构成真实多板共同时间资格。

寄存器中的配置、计划队列和 scheduled-start 计数不能冒充实际输出身份。动态模型的
`effective_sample0` 与谱栅格以实际 SPEC v6 包头为证；新接口不提供猜测值。Hub/X 应先
保存批准约束，再用实际输出证据显式绑定执行身份。各板 source epoch 是板内身份；
Hub 的全局源目标需另存 board → source epoch / mapping 关系，不能将不同板相同数字当成同源证明。

离线验收覆盖完整16端点、非连续端口、停流和所有权拒绝、源运行时身份保持、
读回不符、写入中断及未知事务不重放。硬件部署、实际接收和科学资格仍待独立执行。
