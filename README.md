# Route-all-pcb

**Track 1 · 高速 PCB 固定布局布线基准 v1.7.6**

给定 KiCad 空板、器件布局和工程规则，布线器需为每道题提交一份布线后的 `.kicad_pcb`。评测端独立检查设计是否保持不变、网络连通性、铜违规和制造线宽，并按每条规则的最不利可行通路计算单值 HS-Score。

[评分器与安装步骤](for_score/benchmark_v1.7.6/README.md) · [多路径说明](for_score/benchmark_v1.7.6/MULTIPATH.md) · [评分协议](for_score/benchmark_v1.7.6/PROTOCOL.md) · [DQ-Mar 时延模型](for_score/benchmark_v1.7.6/TOF.md)

## 选择输入

| 用途 | v1.7.6 附件 | 内容 |
| --- | --- | --- |
| 运行布线器 | `Route-all-pcb-v1.7.6-timed-private.zip` | 空板、KiCad 工程、设计规则、题面与索引 |
| 本地评分 | 另需 `benchmark-v1.7.6-scoring-data.zip` | 固定评分底板、豁免规则和任务摘要 |

每个 ZIP 附有独立的 SHA-256 校验文件。只运行布线器时，解压第一份 ZIP，按 `cases.csv` 选择题号，保留前导零。每次仅将对应的 `catalog/<id>/exam/` 提供给布线器。评分时保留两个 ZIP，在 [v1.7.6 目录](for_score/benchmark_v1.7.6/) 按说明安装并运行。合成样例可在下载题库前单独运行。

## 评测范围

| 集合 | 题目 | 硬件家族 |
| --- | ---: | ---: |
| 开发集 | 18 | 18 |
| 测试集 | 109 | 93 |
| 正式计时全集 | **127** | **111** |

原登记目录中另有一题（59 号）处于隔离状态。开发集与测试集按硬件家族划分，二者没有家族重叠。测试集已用于研究，不能视作未见盲测集。每个方法、每题、每颗种子限 3,600 秒，布线进程树合计限 8 GiB。单板直接检查不授予计时排名。

本版提供评分器和任务输入，不含真实测评结果或人类布线答卷。各板卡的上游许可和署名需在公开前逐项核对。

[Core30](core30/README.md) 已指向 v1.7.6。安装后可运行 python -B -X utf8 core30/run.py preview 03 离线核查。正式实验和历史作业分开存放。
