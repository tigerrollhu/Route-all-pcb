# PCB Benchmark v1.8 · Harbor 试跑

## WP3 端到端验收

在 WSL2 Ubuntu 仓库根目录使用 Harbor 0.32.0 所在虚拟环境。两个镜像均须已按下文构建，构建生成的 `harbor/docker/images.json` 是本机摘要清单。将两个原始 ZIP 放入 `harbor/.runs/downloads/`，也可显式传入 `--exams`、`--fixed`。合成题不依赖 ZIP。以下前两组命令离线运行。

```bash
P="$HOME/.local/share/uv/tools/harbor/bin/python"
"$P" -B harbor/tests/test_wp3.py -v
"$P" -B harbor/tests/pi_transports.py

"$P" -B harbor/build_tasks.py --subset wave1 --output harbor/.runs/public-wave1
```

`pi_transports.py` 先检查五种 Pi 传输，再用本地模拟上游、真实 Pi 容器和独立裁判跑两次合成题，分别验证阈值压缩和 HTTP 400 恢复。证据保存在 `harbor/.runs/pi-smoke-*/trial/`。测试不读取订阅登录文件，模拟用量只用于验证记账。

构建器支持 `synthetic`、`wave1`、`core30`、`full127`，用 `--case 70` 等参数限制到集合内的一题。真实题先检查归档 SHA-256、127 个字符串 ID 和成员摘要，再由可信裁判内原有的 `init_cases.register` 核对所选题的完整 task_sha。合成题只修改测试副本的时间预算并重新签名。每次运行创建新目录和新计划，禁止覆盖已有计划。以下探测和两次试跑都消耗订阅额度。

每次启动必须用 `--context` 声明该模型在所选上游的原生上下文长度，最低 40960 tokens。请先按模型规格设置 `NATIVE_CONTEXT`。控制器不猜测窗口大小。所有模型统一启用 Pi 1.3.0 自动压缩，固定 `reserveTokens=16384`、`keepRecentTokens=20000`，关闭自动重试。压缩使用同一被测模型、推理档位和宿主网关，耗时及用量计入同一 3600 秒试次。详见[压缩与对账协议](docs/PCB-Benchmark-v1.8-Harbor-Pi.md)。

```bash
"$P" -B harbor/gateway/server.py --probe gpt-6.2-sol
"$P" -B harbor/run_trial.py --context "${NATIVE_CONTEXT:?set the native model window}" --subset synthetic --run harbor/.runs/wp3-live/synthetic
"$P" -B harbor/run_trial.py --context "${NATIVE_CONTEXT:?set the native model window}" --subset wave1 --case 70 --run harbor/.runs/wp3-live/board70
"$P" -B harbor/reconcile.py harbor/.runs/wp3-live/board70
```

直接使用 Harbor 的 `Trial.create` 和 `Trial.run`。任务声明独立裁判镜像和内置测试脚本。需用本控制器提供签名计划、试次及只读挂载，通用的 `harbor run -p` 缺少这些组织端输入。Harbor 默认 Docker 网络策略可使用辅助容器，本适配环境用 Docker 的 `--network=none`，按摘要启动镜像，校验实际网络、cgroup 上限和交换空间。仅将空题面目录和两个独立 socket 只读挂入作答容器。计时开始后才复制四份公开文件。Linux 共享内存临时存放 Unix socket，退出时清理。每个任务从空会话开始。每个计划使用一个种子，默认 7，按题串行。

订阅模式默认 `--mode openai-codex --model gpt-6.2-sol --effort medium`。宿主机网关独占读取 Windows 用户的 Codex 登录文件，沿用宿主机 HTTPS 代理。遇到 401 才尝试一次 OAuth 刷新，刷新结果仅保存在内存中，不写回登录文件。Pi 端使用 Responses 客户端加临时 bearer，网关将初始系统消息转换成 Codex instructions。只允许登记的模型，`--alias` 映射到同一个上游 ID，`--snapshot` 登记可接受的返回 ID。禁止上游搜索、外部文件和转发地址。TCP 监听仅供隔离网络部署调用 `gateway.server.listen(gateway, (host, port))`，主流程使用 Unix socket。

| 其他模式 | 仅宿主机读取的环境变量 |
| --- | --- |
| `openai-responses`、`openai-completions` | `OPENAI_API_KEY` |
| `anthropic-messages` | `ANTHROPIC_API_KEY` |
| `google-generative-ai` | `GEMINI_API_KEY` |

使用其他模式时需明确选用支持该协议和推理设置的型号。离线传输测试只检查 Pi 实际请求是否能通过网关校验，不代表对应服务商完成了实付推理。上游事件逐条检查后整轮返回，未知用量保留 null。输入包含缓存读取，输出包含推理，不重复相加。订阅缺少价格时保留 Harbor 的空费用。工具和 Pi 目前共享容器用户，不能据此证明同用户脚本绝无额外请求。审计与 Pi 调用数、型号或用量不符时停止入榜。

| 试跑目录内的路径 | 内容 |
| --- | --- |
| `frozen.json`、`plan/plan.json` | 题面和镜像摘要、预算、模型配置、绑定配置摘要的签名计划 |
| `tasks/<id>/`、`catalog/<id>/` | Harbor 公开任务和组织端独立签名的评分题目 |
| `control/<id>/` | 审计日志、签名的实际镜像与资源记录、计时后提供的公开题面 |
| `trials/pcb-<id>/agent/` | prompt.md、pi.txt、pi/sessions/session.jsonl、官方 ATIF-v1.7 trajectory.json |
| `trials/pcb-<id>/` | Harbor config、lock、result 和 verifier/reward.json。完整 reward 保留状态和答卷摘要，Harbor 结果只接收数值字段 |
| `plan/attempts/pi/<id>/<seed>/` | start.json、clock.json、intake.kicad_pcb、outcome.json、evaluation.log 及 score/ 完整证据 |
| `plan/`、`reconciliation.json` | 原程序生成的 paper.csv、leaderboard.csv、pairs.csv、ranking.json 和独立签名对账结果 |

单方法计划没有成对比较。原 paper.csv 是聚合表，按签名计划、排名槽位和原程序的 vector、macro 核对，不向原表添加哈希列。发生异常时保留原目录，先排查网关和裁判证据。已签收的稿件只能原稿重判，不能再从草稿目录选稿。不要公开整个运行目录，其中包含组织端签名材料及私有评分题目。

## WP2 离线验收与运行约定

在 WSL2 Ubuntu 的仓库根目录运行。需要 Linux Docker Engine、BuildKit、cgroup v2、Python 3.11+、curl 和本地 Freerouting 2.6.0 JAR。构建会下载依赖，验收阶段不调用模型。

```bash
bash harbor/tests/verify_wp2_docker.sh
# 只构建镜像，或指定其他 JAR 路径和代理
bash harbor/docker/build_images.sh --fr-jar "$FR_JAR" --build-arg HTTPS_PROXY="$HTTPS_PROXY"
python3 -B harbor/tests/test_intake.py -v
python3 -B for_score/benchmark_v1.7.6/tests/test_linux_compat.py -v
```

脚本默认使用本机的 `/mnt/e/codex/benchmark测评/results/benchmark_v17_reconstruction/validation_phase8b2_routers/lib/freerouting-2.6.0.jar`。可用 `FR_JAR` 覆盖。指定的 JAR 主类版本为 69，使用 OpenJDK 25 headless。构建脚本分开准备两份上下文，验证 JAR、Node 及 Python wheel 的 SHA-256。WSL 回环代理只在构建阶段使用 host 网络。构建完成后保留 `docker/images.json` 中的镜像摘要，正式计划应使用同一组摘要。检查实际镜像时，以本次构建的清单为准。

每次验收在 `harbor/.runs/wp2-*/` 下新建独立的测试密钥、题库、计划、各次尝试、评分证据和 Harbor 摘要。这些文件均在 Git 忽略范围内。合成题的原预算为 60 秒，验收仅将测试副本的预算改为 3600 秒并重新签名。查看 `plan/paper.csv`、`plan/pairs.csv` 和 `logs/<method>/reward.json`。原始分数保留完整精度，示例的预期值按四位小数核对。测试机器未安装 Node 时，主机客户端单测会跳过，Docker 验收仍会通过 Pi 的扩展加载器实际调用工具。

## 组织端收卷

先在裁判镜像内用原程序生成签名计划，所有试次共用相应的组织端密钥。控制器为每个试次生成独立的高熵 `PCB_INTAKE_TOKEN`。启动收卷后才复制公开题面。下例中的 `PLAN`、`PRIVATE`、`METHOD`、`CASE`、`SEED` 和 `SOCKET` 均由控制器提供。

```bash
export PCB_INTAKE_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
python3 -B harbor/intake/server.py --plan "$PLAN" --private "$PRIVATE" \
    --method "$METHOD" --case "$CASE" --seed "$SEED" --socket "$SOCKET"
```

- `PRIVATE` 指向包含 32 字节 `organizer.key` 的目录。收卷端校验计划签名并持久化签名的 `start.json`。同一主机、同一次开机内重启沿用原起点。主机重启或组织端存储异常后应暂停该试次并人工核查。
- Unix socket 放在仅组织端可进入的 Linux 目录中，权限为 0666。只挂载 socket 文件到 `/run/pcb-intake/intake.sock:ro`，向作答容器传入对应的 `PCB_INTAKE_SOCKET` 和 `PCB_INTAKE_TOKEN`。WSL 的 Windows 盘不支持绑定 Unix socket，测试用 Linux 共享内存暂存通信端点。也可用 `--tcp HOST:PORT` 和 `PCB_INTAKE_URL=http://HOST:PORT`，限隔离网络使用。
- `GET /time` 和 `POST /submit` 均要求 `X-Intake-Token`。提交使用固定 Content-Length 的原始字节流，最大 256 MiB。组织端文件系统应支持硬链接和 fsync。收卷以完整文件落盘后的单调时钟为准。持久化的 `clock.json` 是控制器的签收信号。进程内也可用 `Intake(..., on_submitted=...)` 接收通知。
- 控制器负责在签收或截止时停止作答、撤销权限并关闭收卷服务，然后启动裁判。未交卷时明确传入失败状态。若只有孤立的 PCB 而无签名回执，保留现场核查。禁止从草稿选稿或重新计时。

## 作答与裁判

作答使用 `pcb-bench-agent:v1.8`，只读挂载公开的 `/exam`，保留容器本地的 `/work`。离线测试使用 `--network=none --memory=8589934592 --memory-swap=8589934592`。显式加载 `-e /opt/pcb-tools/pi_extensions/submit_pcb.ts`，仅注册 `submit_pcb(path)`。

```bash
pcb_time.py
pcb_freerouting.py /exam/input.kicad_pcb /work/try1.kicad_pcb
pcb_drc.py /work/try1.kicad_pcb -o /work/drc.json
submit-pcb /work/try1.kicad_pcb
```

每次布线在 `/work/fr-*/` 保存 DSN、SES、运行日志和耗时。可多次调用。最后一条命令与 Pi 工具共用客户端，接受后本试次已结束。

裁判使用 `pcb-bench-verifier:v1.8` 的 `/tests/test.sh`。为满足 `common17.dest()`，直接挂载到 `BASE=/opt/route-all-pcb/for_score/benchmark_v1.7.6` 下。运行 UID 须能读取密钥并写入对应试次。完整示例见 [docker_lifecycle.py](tests/docker_lifecycle.py)。

| 容器路径 | 权限 |
| --- | --- |
| `$BASE/catalog`、`$BASE/private/organizer.key`、`$BASE/plan/plan.json` | 只读 |
| `$BASE/plan/attempts/$PCB_METHOD/$PCB_CASE/$PCB_SEED` | 当前试次可写 |
| `/logs/verifier` | 当前摘要可写 |

传入 `PCB_METHOD`、`PCB_CASE`、`PCB_SEED`，保留题号前导零。未收件时另传 `PCB_FAILURE=MISSING|TIMEOUT|ROUTER_FAILURE` 和组织端测得的 `PCB_ELAPSED_S`。收到有效回执时优先判定该稿。裁判故障返回非零并记录 `INVALID_OR_EVALUATION_ERROR`，原排名程序会阻止出榜。在可信裁判中挂载完整计划后执行以下命令。重判完成后再次运行同一试次的 `/tests/test.sh` 可重新生成摘要。

```bash
python bench.py rescore --plan plan --case "$PCB_CASE" --method "$PCB_METHOD" --seed "$PCB_SEED"
python bench.py rank --plan plan
```
