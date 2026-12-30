# 题库清洗与封版

各版的做法不同。v1.7.4 从原题清洗得到，见下文。v1.7.5 只换版本，见 [v175](v175/seal.py)。v1.7.6 从已安装的 v1.7.5 生成，只按 [corrections.json](v176/corrections.json) 改 15 题：

```powershell
python -B prepare/v176/seal.py source                                          # 登记打分器指纹
python -B prepare/v176/seal.py from175 ...\benchmark_v1.7.5\catalog release    # 套用改正、打成两个 ZIP 并登记摘要
```

清单写明每题的间距底线、出处，以及其他改动的位置、旧值和新值。旧值对不上就停下。空板、底板和豁免清单逐字节不变。

## v1.7.4

从已安装的 v1.7.3 题库生成 v1.7.4。127 题走同一套流程，没有按板写的特例。v1.7.3 目录只读。

```powershell
$src = '...\for_score\benchmark_v1.7.3\catalog'
$kicad = '...\KiCad\bin\python.exe'

python -B prepare/clean_tasks.py --source $src --kicad $kicad --first-core30   # 清洗，先 Core30 再其余；中断后重跑会接着做
python -B prepare/check_tasks.py --source $src                                 # 逐题验收，有一项不对就返回 1
python -B prepare/seal.py source                                               # 登记打分器指纹
python -B prepare/seal.py tasks build/tasks release                            # 打成两个 ZIP 并登记摘要
python -B for_score/benchmark_v1.7.4/init_cases.py --install release/Route-all-pcb-v1.7.4-timed-private.zip release/benchmark-v1.7.4-scoring-data.zip
python -B prepare/blank_all.py                                                 # 每题的空板过一遍正式打分器
```

一次只跑一块板。内存不够时会等，KiCad 检查卡住会自动重试。

## 每题做了什么

| 项目 | 做法 |
| --- | --- |
| 铺铜 | 以评分底板为准，考卷和评分用同一个文件 |
| 答案痕迹 | 去掉泪滴铜皮、绕线图形、标题栏 |
| 项目信息 | `board_id` 只留题号；`family_id` 换成代号，分组不变；工程名、路径、图纸文件名、文本变量内容换成中性内容 |
| 网络类 | 线宽、过孔若违反板子自己的规则，改到允许的最近值；规则不改 |
| 铜区编号 | 共用编号的换成各自的编号，算法与打分器相同 |
| 空板自带错误 | `starved_thermal`、`isolated_copper` 按焊盘和铜区逐条登记数量 |

元件、焊盘、外框、铜层图形、其余铜区清洗前后逐项比对，有变化就报错停下。

少数板的规则要求内层和外层用不同线宽，一个网络类只能填一个值。这时按外层填，内层以板子自带的分层规则为准。

## 人工原板和旧答卷

新题没有泪滴。原板若带泪滴，先处理再登记摘要：

```powershell
& $kicad -B prepare/clean_finished.py 原板.kicad_pcb 新原板.kicad_pcb
& $kicad -B prepare/clean_finished.py 旧答卷.kicad_pcb 新答卷.kicad_pcb --onto 新题的\exam\input.kicad_pcb
```

第二条把旧题上布好的线搬到新题的空板上。v1.7.3 的答卷不能直接交给 v1.7.4，铺铜不同会被判为改动底板。
