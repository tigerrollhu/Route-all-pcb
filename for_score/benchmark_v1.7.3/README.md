# 高速 PCB 布线评分器 v1.7.3

本目录用于 Track 1 固定布局布线。单板输入为原题号和一份布线后的 KiCad PCB。支持单板检查、证据复核和本地计时排名。计分定义见 [PROTOCOL.md](PROTOCOL.md)，DQ-Mar 的时延模型见 [TOF.md](TOF.md)。

评分核心保持冻结版本，`init_cases.py` 负责独立初始化。它用原任务摘要核对输入，在本机生成专用密钥。各副本的签名独立，不能相互代替。密钥、参考布线和历史回放库不随源码提供。

## 1. 先跑合成样例

在本目录打开 PowerShell。受测环境是 Windows x64、系统 Python 3.12 和 KiCad 10.0.6 自带的 Python 3.11.5。将第一行改为实际的 KiCad Python 路径。已有对应版本依赖时可设置 `HSBENCH_DEPS` 指向依赖目录，跳过第一条 pip 命令。

```powershell
$env:KPY = 'C:\Program Files\KiCad\10.0\bin\python.exe'
& $env:KPY -m pip install --only-binary=:all: --target .\deps numpy==2.4.6 shapely==2.1.2
python -B init_cases.py --demo
python -B bench.py score --case examples/compiled --pcb examples/complete.kicad_pcb --out checks/demo
python -B bench.py verify --case examples/compiled --job checks/demo
```

预期 Rout 为 100，physical 为 1，HS-Pot. 约为 89.5376。直接检查时 CP 为空，official 为 false。每次评分需使用新的输出目录。程序严格核对 [environment_lock.json](environment_lock.json) 中的二进制、包文件和系统语言。若报告运行环境不一致，请检查安装版本及系统环境。

## 2. 安装正式计时题

需要同一版本的两个 ZIP。将它们放到同一目录，在下例中替换下载路径。程序直接读取 ZIP 并校验摘要，无须手动解压。

| 文件 | 用途 |
| --- | --- |
| `Route-all-pcb-v1.7.3-timed-private.zip` | 供布线器使用的题面及工程规则 |
| `benchmark-v1.7.3-scoring-data.zip` | 评分底板、豁免规则和任务身份摘要，仅供评测端使用 |

```powershell
$dir = Join-Path $HOME Downloads
python -B init_cases.py --install "$dir/Route-all-pcb-v1.7.3-timed-private.zip" "$dir/benchmark-v1.7.3-scoring-data.zip"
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

结果见 `checks/board08/result.json`。直接检查给出几何资格及未按计时资格归零的质量区间，不能替代计时排名。请勿将生成的 `private/`、`catalog/`、作业、答卷或密钥提交至 Git。

## 4. 验证计时排名

计时演示使用合成板和本机可信脚本。系统 Python 需安装 pywin32。

```powershell
python -m pip install pywin32
python -B tests/demo_plan.py demo01
```

演示期望 direct、spaced 通过 CP，open、absent 得零分。参见 [计划样例](examples/plan.json)。真实评测以 `catalog/08` 等路径替换样例路径，依次运行 `bench.py plan`、`run`、`rank`，查看计划目录中的 `paper.csv`、`leaderboard.csv` 和 `pairs.csv`。每次限 3,600 秒、8 GiB。计时器的资源限制不能隔离文件访问，不可信的布线程序需要另行隔离。无参考库时不解读人类差距和胜率。
