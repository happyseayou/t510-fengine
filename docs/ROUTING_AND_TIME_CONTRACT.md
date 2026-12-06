# TIME／SPEC 路由与共同时间证据

在 current core3a 的 SPEC 工作点下，板卡发送全部 16 个 SPEC 块，X-engine 按配置选择处理频段。
发送中的端点和对应硬件路由均须使能。路由或端点错误会计入硬件丢弃。

## 工作台流表 `t510.flow-routing.v1`

`GET /api/v2/capabilities` 的 `operations.flow_routing` 声明支持的工作点、端点和板级控制范围。
`GET /api/v2/routing/flows` 提供板号、实际工作点、板级源 IP/MAC、24 个端点的寄存器读回、
TIME/SPEC 路由项、`route_sha256` 和以十进制字符串表示的 `observed_at_unix_ns`。
每个 UDP 流使用端点自己的源端口，`source.src_port` 是板级寄存器读数。

| 工作点 | 写入时提交的活动端点 |
| --- | --- |
| 160 或 320 MS/s `spec_only` | EP8–23 |
| 160 或 320 MS/s `time_only` | EP0–7 |
| 160 MS/s `time_spec` | EP0–23 |

- SPEC block 0–15 对应 EP8–23，每块包含连续 256 个频点和本板八路输入。
- 标准 TIME 按包序号低三位分配 EP0–7。一包携带 `time_input_mask` 选中的输入。
  完整时域录制需要接收全部八路。流表提供实际 `time_input_mask`、
  `time_multiflow` 的使能、基址和路数，以及含 `input_mask` 的 TIME 路由项。
- `hit_count` 是 32 位硬件路由项命中计数，随板端清流或计数回绕变化。
  标准 TIME 的一个路由项对应八个分流端点，使用同一个计数。计数反映板端打包，
  接收端实收与丢包须从接收端取得，交换机状态须从交换机取得。

`POST /api/v2/routing/flows` 使用 `expected_board_id`、`receiver_stream_accepting: false`、
`expected_route_sha256` 和 `endpoints`。每个端点沿用下节的地址和端口字段，
填写正确的 `TIME` 或 `SPEC` 并置 `enabled: true`。Hub 按当前工作点合并完整活动表，
使用 GET 返回的 `route_sha256`，并在提交前停止受影响的接收与录制。
配置摘要覆盖板号、工作点、板级源、端点、TIME 输入掩码和路由映射。
时间戳、启停状态和命中计数可独立变化。

Agent 核对四个 `X-Science-*` 头、原路由摘要、实际工作点、停流与同步状态，以及空闲的
receiver 模型队列。在同一个硬件锁内先持久化操作意图，再修改有差异的端点并读回整板。
应答包含 `changed_endpoint_ids`、`previous_route_sha256`、实际 `route_sha256`
和 `preserved_identity`。后者保存独立源身份、时间映射及 receiver 队列的前后证据。
源可在改路由时继续运行。板级 receiver 的启停和模型队列由同一个控制者协调。

超时或中断时，使用 `GET /api/v2/operations/{operation}` 查询原 UUID。

- `DONE` 保存原始读回，`applied=true` 表示板端配置已经核实。
- `REJECTED` 表示工作点、路由摘要或停流等写前条件不符，保留原请求和原因。
- `UNKNOWN` 保留原请求、占用及可能的部分写入现场。读回流表和源状态后对账，必要时
  由原控制者执行受控 STOP。Agent 禁止重放未确认的原写入，停止后仍可查询原回执。

新操作的 `request_hash_kind` 为 `legacy`。对
`{"command":"flow-routing-configure","body":原请求,"owner":所有者}`
按键排序、以紧凑 JSON 序列化后计算 SHA256。所有者对象包含 `owner_id`、
`owner_generation` 和 `observation_id`。相同 UUID 绑定同一意图。
完整机器接口见 [Board Agent OpenAPI](../rust/t510_board_agent/assets/openapi.json)。

## 已有 SPEC 路由接口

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

## 共同时间证据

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
