# Core30 模型接入

在 [models.example.json](models.example.json) 的数组里为每个模型放一个对象，另存为 models.json。调度器保管对话记录，每轮发送可见消息，接收一条助手回复。传输层只负责收发文本和用量。模型提出的动作由评测端另行检查、执行和计时。

每个 id 只用英文字母、数字、点、下划线和短横线，首字符用字母或数字，最长 20 个字符。登记前由组织者确认模型、推理设置、工具权限、上下文、额外指令和服务渠道符合方案，再将 controls_confirmed 设为 true。此字段是人工确认记录，不能自动证明服务端行为。

## 通过 API 接入

以下是单个模型配置示例。将示例地址、模型版本和变量名替换成已授权的实际值。密钥仅供可信传输进程从环境变量读取，请勿写入配置文件、提示词、参数或日志。

~~~json
{
  "id": "example_api",
  "model": "example-model-snapshot",
  "channel": "api",
  "reasoning": "medium",
  "controls_confirmed": false,
  "connection": {
    "type": "chat_completions",
    "url": "https://api.example.invalid/v1/chat/completions",
    "api_key_env": "CORE30_MODEL_KEY"
  }
}
~~~

只支持 Bearer 鉴权的兼容 Chat Completions 接口，请填写完整 HTTPS 请求地址。仅本机回环地址可使用 HTTP。适配器拒绝重定向、含用户名或密码的 URL、查询参数和片段。禁止用 URL 路径传入密钥。

请求以非流式方式发送 `model` 和 `messages`。`reasoning` 为 `default` 时不传 `reasoning_effort`，其他值原样发送。请事先核对模型支持的配置。服务不接受参数时本轮失败，不会自动降档或重试。

响应取 `choices[0].message.content`。服务返回的 `model` 必须和配置逐字一致。若服务会把别名展开成具体版本，使用服务允许直接请求且会原样返回的版本名。无法核实版本时不要把该通道当作已验证的固定模型。

## 通过 Codex 订阅通道接入

将 [models.codex.example.json](models.codex.example.json) 复制为 `core30/models.codex.json`。填写当前授权的准确模型 ID、推理档位、可信客户端 `codex.exe` 的绝对路径和 64 位小写 SHA-256。示例中的路径、模型和全零摘要均为占位值。先核对客户端来源，更新后重新核对摘要。

~~~powershell
(Get-FileHash -Algorithm SHA256 -LiteralPath 'C:/path/to/codex.exe').Hash.ToLowerInvariant()
~~~

通道通过本机 App Server 管理登录。下列前两条会启动本机客户端，第二条还会发送合成模型请求并消耗额度。只检查计划结构时使用最后一条。

~~~powershell
python -B -X utf8 core30/codex_transport.py
python -B -X utf8 core30/codex_transport.py --smoke
python -B -X utf8 core30/run.py plan --name codex_preview --models core30/models.codex.example.json --boards "@core30/boards_wave1.txt" --repeats 1 --dry-run
~~~

登记真实计划时请显式指定 `--models core30/models.codex.json`。适配器检查客户端报告的实际模型、推理档位、会话隔离及工具权限，遇到模型切换或未登记的工具调用时停止。客户端上报信息不能证明服务端内部行为。登记时选择 `--boards unseen_demo` 可用单独的合成试次检查接入，执行该批次的 `start` 会真实调用模型。

## 通过其他订阅桥接程序接入

需要厂商授权的外部程序自行处理登录。下方的程序路径和脚本路径仅为配置示意。请替换为本机的绝对路径。适配器用独立临时工作目录直接启动程序，不经过 shell。它仅传递 `env_names` 明确列出的环境变量，Windows 另保留 `SystemRoot`。如需访问已登录的用户配置，按厂商要求列出必要的变量名。

~~~json
{
  "id": "example_subscription",
  "model": "example-model-snapshot",
  "channel": "subscription",
  "reasoning": "default",
  "controls_confirmed": false,
  "connection": {
    "type": "command",
    "argv": ["C:/path/to/python.exe", "-I", "-B", "C:/path/to/vendor_bridge.py"],
    "env_names": []
  }
}
~~~

每轮从标准输入读取一份 UTF-8 JSON，读到 EOF。一次请求的示例如下。

~~~json
{
  "model": "example-model-snapshot",
  "reasoning": "default",
  "messages": [
    {"role": "system", "content": "Return a single text action."},
    {"role": "user", "content": "Inspect the candidate."}
  ],
  "timeout_s": 25
}
~~~

1. 按原顺序转发所有消息，保留 `system`、`user`、`assistant` 的角色和正文。不得将系统提示降为用户消息或拼入本机目录、环境变量、登录信息及历史会话。
2. 只向指定模型请求一次文本回复，遵循指定推理设置和剩余时间。禁用厂商客户端的额外工具、搜索、文件读写、自动检查、记忆、模型回退和自动重试。不得自行执行模型返回的动作。无法关闭这些能力时，该桥接程序不适合固定框架比较。
3. 从服务响应核实实际模型版本。成功时只在标准输出写一份 UTF-8 JSON，以退出码 0 结束。`model` 必须来自服务实际报告，禁止直接照抄请求字段。适配器再次检查相等性。缺少身份信息或无法确认模型时应返回非零退出码。

~~~json
{
  "model": "example-model-snapshot",
  "text": "{\"action\":\"drc\",\"purpose\":\"check candidate\",\"argument\":\"candidate.kicad_pcb\",\"timeout_s\":0}",
  "usage": {
    "input_tokens": 120,
    "output_tokens": 35,
    "cached_input_tokens": 64,
    "reasoning_tokens": null
  }
}
~~~

`text` 是助手原始文本。`usage` 只报本次请求的实际用量，未知填 `null` 或省略。输入总数已含缓存输入，输出总数已含推理用量。不得把缺失视为零。示例数字仅说明格式。

命令桥接程序属于可信传输端。临时工作目录和环境变量白名单没有限制该程序自身的系统权限。应先审查它是否确实关闭额外操作，是否准确上报服务身份，是否清理超时子进程。适配器不采集其标准错误输出。错误消息不附带返回正文、请求头或完整命令行。

## 离线核验

在项目根目录用 Python 3.12 运行以下 PowerShell 命令。第一条将一份测试请求传给离线样例，仅返回固定动作文本。第二条验证两种传输方式，包括错误与超时处理。

~~~powershell
'{"model":"core30-offline-demo","reasoning":"default","messages":[{"role":"system","content":"probe"}],"timeout_s":10}' | python -I -B core30/tests/fake_bridge.py
python -B -m unittest discover -s core30/tests -p test_providers.py -v
~~~

离线样例 `tests/fake_bridge.py` 不使用账号和网络，固定模型名为 `core30-offline-demo`，仅接受 `default`。它拒绝含历史助手回复的第二轮，避免误跑整板。样例结果不参与评测。

`validate_config(config)` 只检查配置格式。`validate_config(config, require_ready=True)` 还检查凭据变量是否存在、命令程序是否可用，不触发登录或网络请求。`make_provider(config).ask(messages, timeout_s)` 每次返回上例的三个字段，失败抛出 `ProviderError`。API 超时用于网络阻塞操作，整次运行的墙钟截止由外层计时器执行。
