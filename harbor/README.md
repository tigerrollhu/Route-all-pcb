# WP2 离线验收与运行约定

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
