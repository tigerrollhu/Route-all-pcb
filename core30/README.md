# Core30 高速 PCB 大模型测试框架

Core30 在 [v1.7.6 固定布局题库](../for_score/benchmark_v1.7.6/README.md) 上运行多模型评测。调度器按板交错执行模型，记录独立试次。模型可使用隔离 Python、KiCad DRC 和 Freerouting，并须显式提交 PCB。评分与排名由 v1.7.6 控制器完成。

入口是 [run.py](run.py)。[30 板清单](boards_core30.txt) 中的前 12 题构成[首批清单](boards_wave1.txt)。每道题都使用同一份[英文提示词](prompt.txt)，框架自动附加公开题面摘要。这里提供代码和清单，不含账号、模型会话、答卷或实测成绩。

## 板单范围

| 清单 | 板数 | 硬件家族 | 开发集 | 测试集 |
| --- | ---: | ---: | ---: | ---: |
| Core30 | 30 | 30 | 3 | 27 |
| 首批 | 12 | 12 | 2 | 10 |

按 v1.7.6 的 `cases.csv` 划分，70、H38 和 03 属于开发集，其中 70 和 H38 在首批中。报告结果时注明所用清单。首批包含在 Core30 中，两者的板数不能相加。

## 离线预览

使用 Windows x64、Python 3.12。先按[评分器安装说明](../for_score/benchmark_v1.7.6/README.md)安装两份 v1.7.6 ZIP，运行 `init_cases.py --verify`。再回到仓库根目录执行以下 PowerShell 命令。预览不接入模型，不需要单独的隔离运行库。

~~~powershell
python -B -X utf8 core30/run.py preview 03
python -B -X utf8 core30/run.py plan --name preview --models core30/models.example.json --boards "@core30/boards_core30.txt" --repeats 1 --sample 9 --sample-seed 42 --extra-repeats 2 --dry-run
python -B -X utf8 -m unittest discover -s core30/tests -v
~~~

第二条应列出 30 次主测与 18 次追加复测，合计 48 次，不签发计划。单元测试默认跳过 Windows 隔离集成项。如需只测试模型接入协议而不安装题库，参见[接入指南](provider_guide.md)。

## 运行前配置

实际执行和离线合成演示都需要 pywin32 和[两套隔离运行库](RUNTIME.md)。第三方二进制文件需自行准备。通过集成测试后，可用下面的命令在合成板上验证布线、自检、签收、判卷与报告。它只用固定动作，不联系模型服务。

~~~powershell
python -B -X utf8 core30/run.py demo --with-fr
~~~

## 准备实际批次

1. 复制 [models.example.json](models.example.json) 为同目录的 models.json，或通过 --models 指定文件。一个模型放一个对象。API 采用兼容 Chat Completions 的接口。订阅通道可参考 [Codex 配置模板](models.codex.example.json)，其他订阅端可以使用厂商授权的命令桥接程序。具体协议、权限检查与接入样例见[模型接入指南](provider_guide.md)。
2. 将实际密钥放进配置里指定的环境变量。不要把密钥写在 JSON、命令行或提示词中。确认实际模型、推理设置、上下文和工具权限满足统一条件后将该模型的 controls_confirmed 设为 true。该声明由组织者作出。框架会校验响应的模型 ID，无法替你审计服务端隐藏设置。
3. 可使用[完整 Core30](boards_core30.txt) 或[首批 12 块](boards_wave1.txt)。也可以直接写 --boards 03,H03,01。板号一行一个，保留 03、H03 等原始字符串。程序支持任意非空合法子集。隔离题、重复项、未知板号均会被拒绝。
4. 选用下表一种方式组织重复。对所有模型使用同一份题单和追加名单。预先锁定名单与抽样种子，避免观察成绩后再挑题。

| 需要的测法 | 计划参数 | 每模型运行次数（主测 30 块） |
| --- | --- | ---: |
| 全部各一次 | --repeats 1 | 30 |
| 全部各三次，三次都进入主表 | --repeats 3 | 90 |
| 全部一次，自定复测清单再各两次 | --repeats 1 --retest "@core30/retest.txt" --extra-repeats 2 | 30 + 2K |
| 全部一次，按难度抽 9 块再各两次 | --repeats 1 --sample 9 --sample-seed 42 --extra-repeats 2 | 48 |

--repeats 是每块主测板的总次数，省略时为 1。--extra-repeats 是附加次数，只能与 --retest 或 --sample 配合，省略时为 2。两者均接受正整数。--sample 根据当前板单的难度分布按比例分配名额，采用最大余数法，并在各层优先覆盖不同家族，不保证每档数量相同。需要精确指定可直接用 --retest。编号仅标识独立运行，不能保证云端模型输出确定。

### 预览、登记、运行

下面以 9 块复测为例，9 和 42 都可更改。登记命令只保存本地计划和指令。只有 start 会把公开题面摘要及模型在本题查询到的数据送往已配置的服务，可能消耗额度和产生费用。请在确认发送范围和预算后再使用。

~~~powershell
python -B -X utf8 core30/run.py plan --name trial01 --boards "@core30/boards_core30.txt" --repeats 1 --sample 9 --sample-seed 42 --extra-repeats 2 --dry-run
python -B -X utf8 core30/run.py plan --name trial01 --boards "@core30/boards_core30.txt" --repeats 1 --sample 9 --sample-seed 42 --extra-repeats 2
python -B -X utf8 core30/run.py start trial01 --limit 1
python -B -X utf8 core30/run.py start trial01
~~~

--limit 1 只新启动一次，算作正式计划内的一次，不是免费探测。再次 start 跳过已有终态的记录。批次按板交错模型，串行计时。每次独立运行重新建立会话和工作区，每次有 3,600 秒；合成练习板用题面自带的短时限。计时从复制题面至收件，模型调用、格式转换、工具、自检均计入。控制器以 Windows Job 限制整棵进程树合计 8 GiB。模型每轮只能发一个动作，必须明确 submit 并完成签收。没有自动补交。

若服务或执行环境报错，查看对应试次的 router.log、outcome.json 和 worker/summary.json。运行失败会保留，程序因服务或执行异常暂停后可继续未启动的试次。不要删除记录重跑。改动了冻结的提示词、模型参数或执行代码后，另取批次名重新登记。框架不自动切换渠道。

**模型服务短时不可用。** 限流、过载、网关错误（HTTP 408、425、429、500、502 至 504、520 至 529）、断线或空回复时，框架把同一份请求再发一次，每轮最多补发 6 次，间隔 2、5、15、30、60、60 秒；服务给出 Retry-After 时取两者中较长的。等待算在本次 3,600 秒内，对所有模型相同。拒绝类错误（400、401、403、404）、模型不符和订阅额度用尽不重发。补发次数见 summary.json 的 retries。丢失的回复可能已经计费，因此有补发的试次用量标为下限。

**裁判出错或电脑中途关机。** 这样的试次记为未判完，批次继续跑后面的，排名要等它们处理完。

~~~powershell
python -B -X utf8 core30/run.py rescore trial01
python -B -X utf8 core30/run.py rescore trial01 --close "电脑断电"
~~~

第一条重判已收下的答卷，不请求模型。第二条把没有收到答卷、或评分器已失败至少两次的试次记为未完成（0 分）并写明原因。

## 查看结果

~~~powershell
python -B -X utf8 core30/run.py report trial01
python -B -X utf8 core30/run.py analyze trial01
python -B -X utf8 core30/run.py analyze trial01 --rescore
~~~

输出根目录为 for_score/benchmark_v1.7.6/runs/c30_批次名/。冻结控制器要求每个计划的所有板共用重复编号，因此主测和复测分开签发。

| 路径 | 内容 |
| --- | --- |
| experiment.json、prompt.txt | 实际模型配置、题单、重复编号、源码摘要及当次提示词副本 |
| main/、repeat/ | 独立签发的计划、收件、评分与官方裁决。没有追加测试时不创建 repeat |
| report/README.md、leaderboard.csv | 主测结果、渠道、用量和耗时。未完成时显示进度 |
| report/attempts.csv、pairs.csv | 每次状态、同板胜负 |
| report/metrics_detail.csv、common_metrics.csv | 副表。逐板六项高速指标，以及两两共同布通的板上的六项均值 |
| report/stability.csv | 同板合并主测与追加结果。主榜不使用追加结果，不择优 |
| diagnostics/stages.csv、changes.csv | 可选阶段核对、开路和违规变化、原线段及过孔按对象数精确保留比例 |

report 调用冻结评分器的排名和复核流程。主表按 HS-Score 从高到低展示，含 CP、Rout、HS-Score、HS-Upper、WL、Via 六项。正式两两判决见 pairs.csv，与主表用同一个分数，没布通的板按 0 分计。Rout 只展示，不参与排名。违规答卷记为 REJECTED_SUBMISSION，只有那一次计 0 分，批次继续。超时及未交保留在分母，未实测的原始量留空。模型用量缺项不估为零，费用以服务商账单为准。

analyze 默认只读现存快照和检查数据。--rescore 会对有留档且需要独立核对的中间稿执行本机几何检查，可能耗时并占用额外磁盘，不接入模型、不授予正式 CP、不更换终稿。线段精确保留比例不等于旧实验按导线长度计算的重叠率。

运行记录内含模型配置、完整动作、工具输出和提交文件。保留在本机，勿随代码提交。使用同一工作区恢复已有计划，修改代码、提示词或模型参数后另建批次。
