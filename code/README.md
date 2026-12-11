# 高速 PCB 自动布线 Benchmark v1.5

Benchmark v1.5 用于在固定布局下评测 PCB 自动布线。封版题库有 128 道题，涵盖 112 个硬件家族，官方划分为 Dev 18 道和 Test 110 道。

## 下载

在仓库的 **Releases** 中打开 **v1.5**。各 ZIP 可独立解压。将需要的附件解压到同一个工作目录。

| 附件 | 内容 |
| --- | --- |
| `benchmark-v1.5.zip` | 完整封版题库。含题板、评分底板、KiCad 工程设置和规则、任务、评分器、冻结清单及基线。 |
| `benchmark-v1.5-human-references.zip` | 128 份人类参考 PCB，逐板匹配冻结清单里的复评输入 SHA-256。用于人类基线复评。 |
| `benchmark-v1.5-results.zip` | 已有的人类复评分数、对照实测分数、验收汇总，以及 PCBR 和 FreeRouting 的提交板与计时记录。 |
| `SHA256SUMS.txt` | ZIP 附件的 SHA-256 摘要。 |

## 校验和评分

从解压后的 `benchmark_v1.5` 目录执行整包校验。校验仅需要 Python 3.11 或更新版本。

```powershell
python -B score_exam.py --verify
```

使用 Windows 上符合 `environment_lock.json` 的 KiCad 10.0.6 Python 环境评分。将 `boards/<ID>/exam/input.kicad_pcb` 和同目录的工程文件交给路由器。将布线后的 PCB 和实测耗时传给评分器，输出目录设在封版目录之外。评分命令和人类参考复评参数见[封版使用说明](benchmark_v1.5/README.md)。

题目定义与基线结果见[评测设计](results/benchmark_v1_5/design_spec_v1.5.md)、[验收报告](results/benchmark_v1_5/ACCEPTANCE_REPORT_v1.5.md)和[人类参考基线](benchmark_v1.5/human_baseline_v1_5.csv)。
