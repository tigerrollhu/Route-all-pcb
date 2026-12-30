# 高速 PCB 布线评分器

当前版本为 **[Benchmark v1.7.6](benchmark_v1.7.6/README.md)**，用于 Track 1 固定布局布线评测。单板结果、排行榜和 Core30 报表统一使用 `HS-Score`。

## 快速开始

1. 进入 [benchmark_v1.7.6](benchmark_v1.7.6/) 目录，按[安装说明](benchmark_v1.7.6/README.md)配置 KiCad 10.0.6 和 Python，先运行合成样例。
2. 从 [Releases](https://github.com/tigerrollhu/Route-all-pcb/releases) 下载 v1.7.6 题面包和评分配套包。保留两个原始 ZIP，用 `init_cases.py --install` 安装 127 道计时题。
3. 使用 `bench.py score` 检查单板答卷，用 `bench.py verify` 复核。正式计时排名请使用 `plan`、`run` 和 `rank`。

每道题对应一份已布线的 `.kicad_pcb` 文件。请保留题号的前导零。布线器只接收对应的 `catalog/<题号>/exam/` 目录。

[评分协议](benchmark_v1.7.6/PROTOCOL.md) · [多路径计分](benchmark_v1.7.6/MULTIPATH.md) · [DQ-Mar 时延模型](benchmark_v1.7.6/TOF.md)

保留 [v1.7.5](benchmark_v1.7.5/README.md)、[v1.7.4](benchmark_v1.7.4/README.md) 与 [v1.7.3](benchmark_v1.7.3/README.md)。各版题库包、作业及签名分别保存。新版题包的生成和封版脚本见 [prepare/v176](../prepare/v176/seal.py)。
