# 高速 PCB 布线评分器 v1.7.6

本目录用于 Track 1 固定布局布线。单板输入为原题号和一份布线后的 KiCad PCB。支持单板检查、证据复核和本地计时排名。计分定义见 [PROTOCOL.md](PROTOCOL.md)，DQ-Mar 的时延模型见 [TOF.md](TOF.md)。

v1.7.6 沿用 v1.7.5 的计分方法：按[最不利通路](MULTIPATH.md)处理真实环路，单板结果和排行榜统一使用数值字段 `HS-Score`，上下界在 `HS-Bounds`。与 v1.7.5 的区别见[第 5 节](#5-与-v175-的区别)。`init_cases.py` 负责独立初始化。它用原任务摘要核对输入，在本机生成专用密钥。各副本的签名独立，不能相互代替。请用签发时的核心和本机密钥核对旧回执，新旧作业分开保存。密钥、参考布线和历史回放库不随源码提供。

## 1. 先跑合成样例

在本目录打开 PowerShell。受测环境是 Windows x64、系统 Python 3.12 和 KiCad 10.0.6 自带的 Python 3.11.5。将第一行改为实际的 KiCad Python 路径。已有对应版本依赖时可设置 `HSBENCH_DEPS` 指向依赖目录，跳过第一条 pip 命令。

```powershell
$env:KPY = 'C:\Program Files\KiCad\10.0\bin\python.exe'
& $env:KPY -m pip install --only-binary=:all: --target .\deps numpy==2.4.6 shapely==2.1.2
python -B init_cases.py --demo
python -B bench.py score --case examples/compiled --pcb examples/complete.kicad_pcb --out checks/demo
python -B bench.py verify --case examples/compiled --job checks/demo
```

预期 Rout 为 100，physical 为 1，HS-Score 约为 89.5376。直接检查时 CP 为空，official 为 false。每次评分需使用新的输出目录。程序严格核对 [environment_lock.json](environment_lock.json) 中的二进制和包文件。Windows 的显示语言和地区可以任选，评分器固定让 KiCad 用英文输出。若报告运行环境不一致，请检查安装版本。

## 2. 安装正式计时题

需要同一版本的两个 ZIP。将它们放到同一目录，在下例中替换下载路径。程序直接读取 ZIP 并校验摘要，无须手动解压。

| 文件 | 用途 |
| --- | --- |
| `Route-all-pcb-v1.7.6-timed-private.zip` | 供布线器使用的题面及工程规则 |
| `benchmark-v1.7.6-scoring-data.zip` | 评分底板、豁免规则和任务身份摘要，仅供评测端使用 |

```powershell
$dir = Join-Path $HOME Downloads
python -B init_cases.py --install "$dir/Route-all-pcb-v1.7.6-timed-private.zip" "$dir/benchmark-v1.7.6-scoring-data.zip"
python -B init_cases.py --verify
python -B tests/test_tof.py
```

每份全新副本只安装一次。共 127 题，111 个硬件家族，排除隔离题 59。使用此处的 `--verify` 检查。原 `bench.py audit-catalog` 面向含隔离题的 128 题组织端全集，原 `replay` 需要另行保管的档案。

## 3. 检查一个真实答卷

仅将对应的 `catalog/<题号>/exam/` 交给布线器。以下示例假定已获得 08 号答卷，保留题号前导零。

```powershell
python -B bench.py score --case 08 --pcb "D:\submissions\08.kicad_pcb" --out checks/board08
python -B bench.py verify --case 08 --job checks/board08
```

结果见 `checks/board08/result.json`。直接检查给出几何资格及未按计时资格归零的几何分，不能替代计时排名。请勿将生成的 `private/`、`catalog/`、作业、答卷或密钥提交至 Git。

### 复查多路径和 UNKNOWN

先读作业中的 `multipath.csv`，其中列出多路径的候选数、最小和最大读数、通过组合数、是否跨限及仍未知的原因。`geometry.json` 保留全部候选读数和路径图。可用上一步的题号和作业目录生成独立诊断。输出必须选用评分器目录内的新目录。命令先验签，仅读取原作业，使用 KiCad 临时副本核查铜形。

```powershell
python -B diagnose_unknown.py --case 08 --job checks/board08 --out checks/board08_diagnosis
```

- `unknown_baseline.csv` 逐项列出参与主分的未知对象。信号与参考同时失败只计一个对象。XT-L 按网登记。
- `path_causes.csv` 汇总每条异常路径影响的对象。跨作业汇总时按 `task_sha`、`submission_sha` 和 `cause_id` 去重。直接检查时 CP 为空，物理资格见 `geometry_CP`。
- `scored_paths.csv` 按已参与计分的环路路径列出所有受影响对象。已按最不利值完成测量的环路不再计入 UNKNOWN。
- `evidence.json` 按 `cause_id` 保存端点、第一条非桥边及绕开该边的局部通路、接触位置或原生连通性。坐标和长度以 mm 为单位。`review` 表示证据不足。诊断表不参与计分或排名。

建图只对贯穿单一接触区域的同宽共线连续线段恢复未拆段的中心投影。圆弧在同网同层且原始端点、中点、圆心、宽度及弧长一致时去重。原铜、线长资源统计和 XT-L 扫描保留全部图元。多路径在每条规则内部计算所有简单通路组合，选取最大不利量。仍无法完整测量的对象保留分母并记录 UNKNOWN。

回归测试在本目录执行。

```powershell
& $env:KPY -B -X utf8 tests/test_path_graph.py
& $env:KPY -B -X utf8 tests/test_multipath.py
& $env:KPY -B -X utf8 tests/test_own_copper.py
python -B -X utf8 tests/test_diagnose_unknown.py
python -B -X utf8 tests/test_tof.py
python -B -X utf8 tests/multipath_demo.py checks/parallel_test
```

最后一条在合成板上比较直线、绕行、并联及反向重排四种走线。检查 `checks/parallel_test/comparison.csv`，并联稿应与绕行稿取得相同分数。每次换一个新的输出目录。

## 4. 验证计时排名

计时演示使用合成板和本机可信脚本。系统 Python 需安装 pywin32。

```powershell
python -m pip install pywin32
python -B tests/demo_plan.py demo01
```

演示期望 direct、spaced 通过 CP，open、absent 得零分，moved（挪动元件）和 foreign（给无关网络加铜）各自记为 REJECTED_SUBMISSION 并得零分，后面的方法照常运行。参见 [计划样例](examples/plan.json)。真实评测以 `catalog/08` 等路径替换样例路径，依次运行 `bench.py plan`、`run`、`rank`，查看计划目录中的结果表。每次限 3,600 秒、8 GiB。计时器的资源限制不能隔离文件访问，不可信的布线程序需要另行隔离。无参考库时不解读人类差距和胜率。

### 裁判中断或出错时

评分器每次最多运行 5,400 秒。某份答卷让评分器卡死或报错时，该位置记为 `INVALID_OR_EVALUATION_ERROR`，其他位置照常进行。处理完才能生成排名。

```powershell
python -B bench.py rescore --plan <计划目录> --case 08 --method <方法名> --seed 1
python -B bench.py rescore --plan <计划目录> --case 08 --method <方法名> --seed 1 --close "两次重判都卡死"
```

第一条重判已收下的原答卷，不重新布线，旧日志保留为 `evaluation_N.log`。第二条把该位置记为未完成（0 分）并写明原因，只在两种情况下允许：根本没有收到答卷（记 `INTERRUPTED`），或评分器已至少失败两次（记 `UNSCORABLE`）。已有成绩的位置不能改。

| 结果表 | 内容 |
| --- | --- |
| `paper.csv` | 主表，按 HS-Score 从高到低。含 CP、Rout、HS-Score、HS-Upper、WL、Via。Rout 只展示，不参与排名 |
| `pairs.csv` | 两两比较，与主表用同一个分数 |
| `metrics_detail.csv` | 副表，逐板列出高速六项，含没布通的板 |
| `common_metrics.csv` | 副表，每个方法的高速六项均值，只算布通的板 |
| `leaderboard.csv` | 全部汇总字段 |

WL 是每个网络的平均线长（mm），Via 是每个网络的平均过孔数，两项都只在布通的板上取平均，`WL_Via_boards` 写明是几块。各方法布通的板不同，这两列不能直接比大小。

## 5. 与 v1.7.5 的区别

| 项目 | v1.7.5 | v1.7.6 |
| --- | --- | --- |
| 系统地区 | 只能在登记过的系统语言下运行 | 不限 |
| 假长度 | 在自己铜皮里来回画的线照算长度 | 只算真正离开自己铜皮的绕线，见[协议](PROTOCOL.md#只存在于图上的长度) |
| 间距 | 14 题里线与线贴到几乎相碰也只给警告 | 每题一条底线，低于它计为错误。设计者写的更宽的间距仍是警告 |
| 75、38、96 题 | 按题面要求布不通 | 线宽要求按成品板放回，见 [corrections.json](../../prepare/v176/corrections.json) |
| 裁判卡死或报错 | 整批停住 | 只影响该位置，可用 `rescore` 处理 |

改过的 15 题是 13、18、38、50、51、63、70、75、84、90、95、96、H02、H06、H32。空板和豁免清单没有改动，只改工程规则，以及 75、96 题面里的线宽和限值。间距底线取设计者自己写的整板最小值；95、H32 的工程没有写，50、84、96 的孔距成品板做不到原值，这几处取成品板的实际值。其余 112 题内容不变，版本标识和摘要更新。

## 6. 版本边界

- 从旧版迁移时改用 v1.7.6 的两份 ZIP。旧作业留在原安装目录，新旧成绩不能混排。v1.7.4 的 `result["HS-Score"]["lo"]` 对应本版 `result["HS-Score"]`。
- 未布通、无必需平面线、候选超限的对象不会因多路径规则而获得满分。硬资格和 XT-L 的铜扫描均保持原逻辑。
- 发布端重建题包的脚本在 [prepare/v176/seal.py](../../prepare/v176/seal.py)。所有题使用同一规则，不能按参考分挑选路径。公开板卡之前仍需逐项核对来源、许可和署名。
