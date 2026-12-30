# Route-all-pcb · v1.7.6

**Fixed-layout, high-speed PCB routing benchmark · Track 1**

Start with an unrouted KiCad design and return one routed `.kicad_pcb` file per case. This snapshot contains the 127 tasks eligible for timed evaluation, organized into 111 hardware families. See [cases.csv](cases.csv) for the split and [USAGE.md](USAGE.md) for the input contract, a worked example and integrity checks.

## 高速 PCB 固定布局布线题库

给定器件布局、板框和工程规则，在每块板上完成布线。每道题提交一份布线后的 KiCad PCB 文件。先用 [08 号题](catalog/08/exam/) 了解文件结构，再按[使用说明](USAGE.md)运行自己的布线器。

| 集合 | 题数 | 硬件家族 | 用途 |
| --- | ---: | ---: | --- |
| `dev` | 18 | 18 | 接口调试与参数开发 |
| `test` | 109 | 93 | 约定测试集，已有研究观测记录 |
| 全部计时题 | **127** | **111** | 全集实验，含开发题 |

两组按硬件家族分离。完整登记目录有 128 题、112 个家族，59 号为协议隔离题，未随本包发放。报告结果时请注明使用的集合及分母。测试集已经用于研究，不应当作未见盲测集。

### 与 v1.7.5 的区别

题号、家族、空板、端点和权重不变。15 题改了工程规则，其余 112 题只更新版本标识。

- 13、18、38、50、51、63、70、75、84、90、95、H02、H06、H32：间距不够以前只给警告。现在规则文件末尾多一条 `smallest gap`，走线和过孔的间距低于它就是错误。设计者写的更宽的间距仍是警告。
- 75：U3 引脚处的走线可以窄到 0.076 mm。38：走线可以穿过 U10 上没有网络的焊盘。两处都和成品板一致，以前按题面布不通。
- 96：线宽由 KiCad 默认的 0.2 mm 改回设计者实际使用的 0.08 至 0.1 mm，相关限值按同一比例更新，走线到孔的间距低于 0.2 mm 是错误。

在自己铜皮里来回画的线不再算长度。旧版签收与成绩不能直接复用。

### 文件与版本

- [题目索引](cases.csv)包含字符串题号、分组、家族、难度、DQ 测量方式、资源预算和输入路径。请保留前导零。
- [catalog](catalog/) 下每题一个 `exam/`，共 508 份原始输入文件。[SHA256SUMS](SHA256SUMS) 用于验证文件内容。
- 题面中的版本标识为 `candidate_v1.7.6`。每个方法、题目、种子独立计时，限 **3,600 秒、8 GiB**。历史 1,800 秒、3 GiB 的实验使用不同预算。
- 这里仅提供题面和说明。评分器、签名服务、参考布线和实验结果均不包含在内。下载本包可以运行布线实验，无法单独签发正式成绩。

### Access and attribution

This is a private research snapshot. The underlying designs have different upstream authors and terms. Keep it private pending a board-by-board review of attribution and redistribution conditions. No blanket license is assigned to the designs here.

本包用于私有研究。各板卡的上游设计来源和许可需要逐项核对，公开前请补齐署名、来源和对应的许可材料。
