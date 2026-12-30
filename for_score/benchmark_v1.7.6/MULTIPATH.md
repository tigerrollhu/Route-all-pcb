# v1.7.6 的多路径计分依据

**在一条规则内，要求每种可行通路组合都经得起相同的几何检查。** 最终读数取该规则的最大不利量。该定义适用于固定端点的布线 benchmark，没有把电流分配、反射或接收波形简化成某条物理“主路”。

## 从工程问题到计分选择

[KiCad 10 PCB Editor 的调长说明](https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html)解释了调长工具对点到点拓扑的要求和遇到分支的行为，也区分了调长与全网铜线求和。[Altium 关于 Signal Length 与 xSignals 的说明](https://www.altium.com/documentation/knowledge-base/altium-designer/signal-length-displays-as-0-or-na-for-nets-in-the-pcb-panel)说明了多节点网络上指定信号端点的用途。这些资料支持固定起点和终点，但没有规定本基准应选哪条闭环路径。

[TI 的 High-Speed Layout Guidelines 第 17 页](https://www.ti.com/lit/an/scaa082a/scaa082a.pdf#page=17)展示了残桩反射和延迟。闭环网络中各支路可能同时参与传输，几何量不能替代含叠层、阻抗、驱动器和负载的信号完整性分析。DQ 的 ps 数值仍按[冻结飞行时间模型](TOF.md)计算。

本版借鉴[Bertsimas、Brown 和 Caramanis 的鲁棒优化综述](https://web.mit.edu/~dbertsim/www/papers/Robust%20Optimization/Theory%20and%20applications%20of%20robust%20optimization.pdf)中对候选集合考察最坏情形的思路。下列计分选择是项目规则，适用于比较几何质量。

|办法|在两条可行路线下的含义|取舍|
|---|---|---|
|固定最短等效长度|只看最短的一条|时差看相对值，最短的读数不保证最不利。等长路线也可能具有不同参考覆盖|
|平均候选信用|每条路线等权|没有电流分配依据。额外制造较优路线可稀释已有差路线|
|全按未知处理|主分信用为 0|即使候选的读数完全相同，也会损失整项信用|
|逐对象最低信用|保留所有候选的最不利读数|不需要概率或额外拟合参数。同一参考在不同对象上可取不同极值，属于保守几何评价|

有一条 7 mm 的配偶线，另一臂有 7 和 9 mm 两种通路。若配对限值为 1 mm，最短路给出 0 mm，而最不利偏差是 2 mm。新版记录 0–2 mm、1/2 个组合通过，按 2 mm 计算一次信用。若原先只有 9 mm，后来增加 7 mm，只要原有通路及其几何量不变，就不能抹掉 2 mm 的偏差。

## 算法和可验证范围

1. 先按原生连通性与桥边判断是否有唯一中心路。使用相同的焊盘、过孔、层对和等效长度模型。路径外的环没有第二条去往终点的简单路径。
2. 有歧义时，在同网多重图中枚举节点不重复的简单路径。保留平行边身份。与 [NetworkX 对简单路径的定义及复杂度说明](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.simple_paths.all_simple_paths.html)一致，最坏情况下候选数可能快速增长。实现仅依赖项目已有运行环境，采用显式栈和[协议中的确定性上限](PROTOCOL.md)。
3. 同一规则的信号和参考取笛卡尔积。Pair-Skew、DQ-Mar、CA-Mar 对每组计算绝对偏差，双臂参考仍取原均值。UCL-Max 对两臂组合重新投影。Ref-Max 按每条通路分别扫描参考铜。候选间不共享路径里程或参考缺口缓存。
4. 同一对象的信用是所有组合的信用最小值。若新增路径只会扩大候选集合，旧候选的几何读数又不变，最小信用不会升高。按网取最差、全体均值、最差十分之一均值和各域等权均为单调聚合。这个性质不涵盖实际改铜导致原路径、参考面或其他网络读数变化的情况。
5. 每条规则独立取极值，不求全板任意一套路线的最小总分。可能出现不同对象选取了同一参考的不同最差路线。本协议只给逐规则保证，没有宣称不同极值能同时发生。
6. 不完整的集合禁止用前缀代替全集。候选超限、必要腿无可测平面段或没有端点路径时继续记 UNKNOWN。未知在主分中只给 0 信用，仍保留原对象、分母和原因。

## 查证一次评分

在 `multipath.csv` 按对象 ID 找到 `paths`、`counts`、`minimum`、`maximum`、`passing` 和 `crosses_limit`。最佳与最差候选索引从 0 开始，按规则的路径顺序排列，最后一个维度变化最快。结果取 `maximum`。相同读数下索引只用于定位一个见证，不决定得分。

`geometry.json` 的 `paths[pid].error` 保留“缺少唯一路径”的原始判断。已完整测量的多路径会增加 `route_graph` 和 `route_count`，每个对象的 `details.candidates` 保留全部组合的几何读数。请按 `result.json` 中参与主分的对象状态统计未知数，不能靠搜索错误字符串统计。复核时由图重新枚举、核对组合数量、每个候选的指标证据及最终归并，再复核签名与摘要。具体命令见 [README](README.md)。
