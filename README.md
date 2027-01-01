# Route-all-pcb

**高速 PCB 固定布局布线基准 v1.8 · Track 1**

[下载 v1.8](https://github.com/tigerrollhu/Route-all-pcb/releases/tag/v1.8) · [Harbor 运行指南](harbor/README.md) · [上下文与用量对账](harbor/docs/PCB-Benchmark-v1.8-Harbor-Pi.md) · [评分协议](for_score/benchmark_v1.7.6/PROTOCOL.md)

给定一块已清除走线的 KiCad PCB，参测者在保持器件布局、板框和工程规则不变的前提下完成布线，提交一份 `.kicad_pcb`。评测先检查合法完工（CP），再用 **HS-Score** 衡量高速布线质量。

v1.8 采用 **Linux / WSL2 + Harbor 0.32.0 + Pi 1.3.0**。Pi 在作答容器里使用 Python、KiCad 和 Freerouting，外部控制器负责计时和收卷，独立裁判容器负责评分。**题库和评分协议沿用 v1.7.6**，所以数据包名称和评分器目录仍保留该版本号。

## 快速开始

### 1. 离线生成合成题

下载并解压 [v1.8 源码包](https://github.com/tigerrollhu/Route-all-pcb/releases/download/v1.8/Route-all-pcb-v1.8-source.zip)，或克隆本仓库。在仓库根目录使用 Python 3.11 或更高版本运行以下命令，无需题库、Docker 或模型密钥。

```bash
python3 -B harbor/build_tasks.py --subset synthetic --output harbor/.runs/demo
```

成功后可在 `harbor/.runs/demo/unseen_demo/` 查看任务指令、`task.toml` 和 `environment/exam/` 下的四份题面文件。每次构建请使用新的输出目录。

### 2. 准备真实板卡

将下列 ZIP 原样放入 `harbor/.runs/downloads/`，保留文件名。可用 [SHA256SUMS](https://github.com/tigerrollhu/Route-all-pcb/releases/download/v1.8/SHA256SUMS) 核对源码包和两个数据包。

| 下载 | 用途 |
| --- | --- |
| [Route-all-pcb-v1.7.6-timed-private.zip](https://github.com/tigerrollhu/Route-all-pcb/releases/download/v1.7.6/Route-all-pcb-v1.7.6-timed-private.zip) | 生成公开任务所需的空板、KiCad 工程、设计规则、题面和索引 |
| [benchmark-v1.7.6-scoring-data.zip](https://github.com/tigerrollhu/Route-all-pcb/releases/download/v1.7.6/benchmark-v1.7.6-scoring-data.zip) | 计时评测另需的固定评分底板、豁免和任务摘要，仅供评测端使用 |

生成首批 12 道题，仍不调用模型。

```bash
python3 -B harbor/build_tasks.py --subset wave1 --output harbor/.runs/public-wave1
```

| `--subset` | 题目数 | 用途 |
| --- | ---: | --- |
| `synthetic` | 1 | 合成练习，验证流程 |
| [`wave1`](core30/boards_wave1.txt) | 12 | 首批试跑，包含在 Core30 中 |
| [`core30`](core30/boards_core30.txt) | 30 | 每个硬件家族选一块板，共 30 个家族 |
| `full127` | 127 | 全部计时题，覆盖 111 个硬件家族 |

可加 `--case 70` 只生成集合中的一题。题号按字符串处理，保留 `03` 等前导零。全库包含开发集 18 题和测试集 109 题，两者硬件家族互不重叠。59 号保持隔离。测试集已用于研究，不应作为未见盲测集。

### 3. 运行计时评测

按 [Harbor 运行指南](harbor/README.md) 在 Linux 或 WSL2 中准备 Docker Engine、BuildKit、cgroup v2、Harbor 和 Freerouting 2.6.0 JAR，构建作答与裁判镜像。通过 [`harbor/run_trial.py`](harbor/run_trial.py) 启动试次，由控制器创建签名计划并提供收卷和判卷所需的挂载。

- 用 `--context` 声明上游模型的原生上下文窗口，至少 40,960 tokens。作答与自动压缩使用同一模型和推理档位，均计入用量。
- 每个方法、题目和种子独立计时 **3,600 秒**，作答容器限 **8 GiB**。模型请求、压缩、工具、自检和签收共用时间预算。
- 允许多次尝试布线。最终通过 `submit_pcb(path)` 显式提交一次，签收即结束。超时后不会从工作目录补交草稿。

## 读取成绩

裁判独立检查固定设计、连通性、铜违规和制造线宽。正式试次未通过 CP、超时、拒收或缺交时，HS-Score 计 0。主榜按 HS-Score 排序，Rout 仅用于诊断。汇总时依次对板内种子、家族内板卡和硬件家族等权平均。单板直接检查不授予计时排名。

| 试次目录中的文件 | 内容 |
| --- | --- |
| `plan/paper.csv` | 主表，包含 CP、Rout、HS-Score、HS-Upper、WL 和 Via |
| `plan/pairs.csv` | 同一计划内不同方法的成对比较，单方法计划无成对结果 |
| `reconciliation.json` | 提交、判卷与模型调用记录的对账结果 |

[评分器说明](for_score/benchmark_v1.7.6/README.md) · [多路径计分](for_score/benchmark_v1.7.6/MULTIPATH.md) · [DQ-Mar 时延模型](for_score/benchmark_v1.7.6/TOF.md)

## 版本与数据使用

v1.8 的模型作答工具和调用规则已有变化。复现旧版 Windows 实验请参阅 [v1.7.6 Core30](core30/README.md)，新旧成绩分开报告。单独运行布线器时，只提供对应题目的 `catalog/<id>/exam/`，评分数据、签名密钥和历史答卷保留在评测端。

发布包不含真实模型成绩或人类参考答卷。请勿公开完整运行目录。使用或再分发板卡前，请逐项核对上游项目的许可、署名和工程元数据。
