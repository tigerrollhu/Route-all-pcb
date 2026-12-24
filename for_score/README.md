# PCB 布线评分器

- **[Benchmark v1.7.3](benchmark_v1.7.3/README.md)** 使用 KiCad 10.0.6，支持单板检查与计时评测。请从这里开始。
- 本目录下原有的 `score.py`、`example/` 和下方说明适用于旧版 V2。两个版本的题目格式不同。

## 高速 PCB 布线评分器 · V2

对应《高速PCB布线评测指标字典_含电源去耦版-v2.xlsx》的 24 项。输入模型是固定布局的 KiCad 板题。每套方法提交一个任务清单，多个板例和重复尝试可以一次评分。所有距离用 mm，时延用 ps，百分比输出范围通常为 0～100。

## 本机运行

在仓库根目录的 PowerShell 中运行：

```powershell
$env:HSBENCH_DEPS = "$PWD/tmp/hs-v2-deps"
& E:/kicad9.0.8/bin/python.exe for_score/score.py for_score/example/task.json --out for_score/example_results
```

`example/` 已包含初始板、初始工程规则、结果板及完整的 24 项校准题。例中第一个尝试交板，第二个尝试无提交，预期宏平均 CP 和 HS-Pass 均为 50%。所有门限都是这块校准板的测试数据。

换机器需要 KiCad 9 的 pcbnew、同版本 kicad-cli、wxPython 和 Shapely 2.x。可用对应 KiCad Python 执行 `-m pip install --target <依赖目录> shapely==2.1.2`，再将 HSBENCH_DEPS 指向该目录。若 kicad-cli 不在 PATH 或 Python 同目录，使用 `--kicad-cli <可执行文件>`。本机已用 KiCad 9.0.8 和 Shapely 2.1.2 验证。运行校准检查：

```powershell
& E:/kicad9.0.8/bin/python.exe for_score/check_example.py
```

## 输入

清单根对象含 `boards` 数组。文件路径均相对于清单所在目录。一个 board 对象包含下列字段。题面和运行时长由评测方提供，布线器只提交布线结果。

| 字段 | 内容 |
|---|---|
| id、initial | 板题标识、删除待布走线后的初始 .kicad_pcb；同名 .kicad_pro 和 .kicad_dru 随板作为冻结的工程规则提供。缺省时采用 KiCad 默认工程设置。 |
| nets | 目标网络的完整 KiCad 网名。用于 Rout、WL、Via。Rout 的初始焊盘簇至少应有一条待完成连接。 |
| support_nets | 参与路径、回流、去耦检查的其他网名，例如 GND。这些网络不计入目标 WL、Via。 |
| editable_support_nets、locked_tracks | 范围外允许改布的辅助网络、额外锁定的走线或过孔 UUID。原有锁定图元及未开放网络的铜受到比对。布局、焊盘标识/位置、层序、板框与铺铜区域也会核对。 |
| budget_s、runs | 统一时间预算，以及每次尝试的 id、board、elapsed_s。无提交也要登记一次 run，省略 board 即可。 |
| paths | 路径名映射到 [起点, 终点]，端点格式“位号.焊盘号”，例如 ["U1.R20","U2.F3"]。两个端点须属于相同网络。 |
| timing | mm_per_ps 按层给传播速度。via_ps 按排序后的起止层给过渡延迟，例如 "B.Cu/F.Cu"。include_package 指定是否按路径叠加 package_ps。模型与规范必须采用同一测量边界。 |
| rules | 每条为 id、metric、hard、limit 及专项参数。id 在板内唯一。hard=true 时 limit 必填；诊断项可省略 limit。实际网络的适用实例须由评测方列全。 |
| waivers | 可选，元素为 [DRC 类型, 排序后的相关对象 UUID 列表]。同一板所有方法使用一致的豁免。 |

评分器在临时工程副本上重铺铜，并在与初始工程同名的副本上对结果执行 KiCad JSON DRC。检查范围是全板。局部题的背景应事先验收或由题面登记豁免。仅以最终图片、Gerber 或评分字典本身作为输入，无法恢复完整的任务与时序规则。

## 指标和专项规则输入

可复制 `example/task.json` 中的实例。下表中的路径名均引用 paths。max 类指标以 <= limit 为合格，合格率与裕量以 >= limit 为合格。每个实例先判门限，再汇总。

| 指标 | 输入、计算与输出 |
|---|---|
| CP、Rout、DRV | 按网络在铜层上合并相交的走线、焊盘、过孔及重铺后的各铜岛，跨层由导通对象连接。仅统计含焊盘的簇 G。Rout＝100 × Σ(G初−G终)／Σ(G初−1)。DRV 计原始 JSON 中未豁免的 error。所有目标网连通、DRV=0 且固定题面完整时单次 CP=100。 |
| WL、Via | WL 累加目标网络走线的 KiCad 原生中心线长度，圆弧取弧长。Via 对唯一过孔对象计数。 |
| Esc-k | 每圈一条规则。pins 给定须逃逸的球，boundary 给定闭合区域顶点。沿连续铜路径搜索是否越界，排除被相关 DRC 错误命中的图元。每圈输出比例和分母。 |
| Neck-L | path、按层 nominal_mm、region 多边形。沿路径合并连续窄线，取最大长度。窄线越出允许区域直接失败。 |
| SPC、Ref-Max | path、reference，每个信号层映射到 {net,layer,allow}。allow 是可选的豁免多边形列表。对有效参考铜区求路径差集，分别计连续段数和最长长度。多路径的 SPC 计数作用域应避免重复主干。 |
| RVR | path、radius_mm、transitions。每种换层按字典序组成层对键，值为 null 表示无需转换，否则给两个 refs，每个为 {net,layer}。地孔需接入两个所需平面。可在转换规则指定 capacitors 双端焊盘列表，检查两端网络、平面接入与距离。 |
| XT-L、BOL | path、other、distance_mm、angle_deg。XT-L 按同层铜边缘间距；列举不同网的干扰组合，排除预期配对的 P/N。BOL 额外给 layers，指定无隔离参考面的层对，按中心线的横向投影距离。两者取最长连续平行区段。 |
| UCL-Max | path 是测量纵向长度的 P 线，other 是同对 N 线。distance_mm 为目标边距，tolerance_mm 为容差，angle_deg 为局部配对夹角容差。合并配对区间后取补集最长段。 |
| SCV | path、distance_mm、angle_deg、min_parallel_mm。只配对同层折返的反向臂，将共线 CAD 小段合并后计超限区间。 |
| Pair-Skew | path、other 两个成员，计算传播时间绝对差。每对可使用不同 limit。 |
| DQ-Mar、CA-Mar | path、ref、window_ps。ref 可为指定参考路径，或一对路径（按两者平均时延作为参考）。按 Δ=t目标−t参考，取 min(Δ−下限, 上限−Δ)。DQ 逐位指定 byte/rank 的 DQS，CA 逐接收端指定同一颗粒的 CK。建议用 id 标明组别、方向、接收端。 |
| Topo-Pass、Stub-L | backbone 指定驱动端至主干终点的路径，loads 依访问顺序列出分支接收端，type 取 point 或 flyby。检查额外终端、未覆盖走线、访问顺序；从每个接收端沿树到主干，量完整支线弧长。跨串联阻容的通道按器件两侧拆成网络规则。 |
| V-Stub | net、z_mm 给出层深（向下递增）。默认按孔自身层对定位导电孔壁，可用 barrel_mm 按过孔 UUID 覆盖背钻后的 [顶部,底部]。逐孔检查两端未使用导电段，取最长。未知的背钻资料需在出题阶段补齐。 |
| Dec-L、Dec-Via | caps 为二维数组，每行代表一个电容，列出需要检查的焊盘端；可只有地端。planes 按网络指定应接入的层。沿铜线搜索接至正确平面的首个过孔，取最短实际线长。Dec-L 也支持端点对象 {"path":"指定电容至芯片路径"}。Dec-Via 在同一规则的电容集合中判定各端最近合规过孔是否专用，应将可能共孔的电容放入同一规则。 |
| Pwr-W | net、min_mm。窄线按层合并后计连续段。默认扫描填铜层相对边界形成的局部窄通道，包含反焊盘轮廓；适合直线或近似平行的边界。scan_layers 可限定扫描层，空列表表示仅查走线。也可用 cuts 指定供流截面，每项含 layer、xy 两端和可选 min_mm，按截线与有效铜区相交长度计宽。指定 cuts 时仅在显式列出的 scan_layers 上附加自动扫描，以免重复计数。 |
| HS-Pass | 单次须限时提交、CP 通过、且所有启用的适用硬约束通过。先在每板内对全部尝试求平均，再对板等权平均。 |

## 输出

`--out/scores.json` 含版本、清单/板文件 SHA-256、每板启用的硬约束、初始与最终连通簇数、每次运行 24 个指标、逐条规则状态和宏平均。`--out/b1_r1/drc.json` 等文件保留 KiCad 原始报告。无提交的运行没有 DRC 报告。

* 单次 CP、HS-Pass 用 0 或 100（%）表示。board 和 macro_percent 两级分别记录板内平均、跨板等权平均。
* 每条专项规则通过 objects 输出 id、实测值、门限、是否硬约束和状态。多数值类指标另给最差值，计数类求和；Esc-k 保留不同圈的独立分母。
* not_enabled 表示题面未启用。not_applicable 表示适用分母为零。unverified 表示必需模型或路径不可得，启用的硬约束出现此状态时本次 HS-Pass 为 0。断线继续参与连接率、CP 和总尝试数。
* WL、Via 是代价对照。比较方法时应限定同板同约束、已合格的解。独立的比较方法分别运行本程序。
* 查看失败原因时先检查 fixed_layout_ok、in_time、原始 DRC，再按 objects 中的 id 找到网络、端点和题面限值。例如 CA-Mar 负数是该路径距预算边界的超限量，单位 ps。

## 模型边界

时序采用分段传播模型。参考面、耦合、电源铜颈及去耦引线属于几何检查。圆弧的几何相交使用最大 1° 的折线近似，中心线分支连接容差为 0.000002 mm。输出取决于铜区质量和所用题面。存在回路或仅经平面连接、无法建立唯一中心线路径时，路径时延等专项会标未验证；连通簇仍按实际铜几何求得。去耦独立孔按局部接入关系判定。电源截面的宽度衡量几何瓶颈，不能据此推断完整 PDN 阻抗、热裕量或实际电流分配。校准板采用示例预算，真实板需要自己的规则和材料数据。
