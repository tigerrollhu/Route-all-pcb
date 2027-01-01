# PCB Benchmark v1.8 的上下文与自动压缩协议

每个模型通过必填的 `--context` 登记所选上游的原生窗口，最低 40960 tokens。组织者负责核实规格。签名计划绑定 `frozen.json`，其中 `context` 直接作为 Pi 的 `contextWindow`。所有模型共用以下 Pi 1.3.0 设置。

```json
{
  "retry": {"enabled": false},
  "compaction": {"enabled": true, "reserveTokens": 16384, "keepRecentTokens": 20000}
}
```

Pi 在估计上下文超过 `contextWindow - 16384` 时自动压缩，尽量保留最近的 20000 tokens。摘要沿用被测模型、推理档位、唯一宿主网关和试次截止时间。模型作答、摘要、工具执行和签收共用 3600 秒。交卷仍需最后一次显式调用 `submit_pcb`。

| 网关记录 | 请求约束 | 核对证据 |
| --- | --- | --- |
| `turn` | 固定作答系统提示和五个工具 | Pi assistant 消息与 ATIF agent 步骤 |
| `compaction` | 固定摘要系统提示、单条用户消息、Pi 原生摘要指令、无工具和缓存写入参数 | 会话压缩条目、`pi.txt` 开始和结束事件、ATIF 的 `pi_event_type=compaction` 步骤 |

Responses 客户端在分段摘要和历史摘要中分别请求最多 8192 和 13107 个输出 tokens，剩余窗口可能进一步限制它们。网关校验该上限。订阅模式沿用 Pi 原生 Codex 的请求格式，上游省略 `max_output_tokens`。Google 模式要求 Pi 能为对应型号明确映射推理档位，拒绝未锁定的动态预算。

预检按解码后的字符数拦截明显失控的请求。最终按上游报告的单次输入量核验，计入缓存读取和写入。成功请求缺少输入或输出用量、任一输入超过声明窗口、调用与日志无法逐条对应，均不能通过对账。上游明确返回上下文溢出 HTTP 400 时只传递固定错误，保留状态和原因。仅在零用量失败消息、上下文删除记录、压缩和继续作答均有对应证据时接受恢复。

Harbor 0.32.0 将压缩用量计入轨迹和试次总量。签名的 `reconciliation.json` 逐题记录 `context_window`、`max_input_tokens`、`compactions`、`compaction_calls`、`overflow_recoveries` 和总用量。旧 WP3 的 `compaction=false` 仅支持无压缩记录，缺少 `kind` 时按作答处理，仍执行同一窗口上限检查。
