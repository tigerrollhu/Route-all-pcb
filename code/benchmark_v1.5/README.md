# Benchmark v1.5

128 道入库题（127 块 `Tier1-Gold` + 1 块 `Tier2-Silver`，112 个独立硬件家族），35 块隔离（`Quarantine`），0 块待确认（`PendingConfirmation`）。

- **官方划分**：`subsets/dev.json`（18 块，Easy/Medium/Hard 各 6 块，100% Gold，与 Test 0 家族重叠）与 `subsets/test.json`（110 块，94 个家族）。
- **时序范围透明声明**：`timing_model_scope = "pcb_only_no_package_table"`（`package_ps = 0`，所有时序裕量基于 PCB 走线+过孔模型，不包含芯片厂商封装延迟表）。
- **人类原板复评基线（128 块，KiCad 10.0.6）**：
  - `Core-Coverage` 均值：94.43%
  - `Core-HS-Pass`：Board-Macro 21.88% / Family-Macro 20.16%
  - `Strict-HS-Pass`：Board-Macro 0.00%
  - `HS-Quality`（连续分）：Board-Macro 69.72 / Family-Macro 69.57
  - `CP-Gated-HS-Score`：Board-Macro 69.22 / Family-Macro 69.01

## 使用方式

使用 KiCad 10.0.6 Python 与 `environment_lock.json` 指定的依赖：
- 整包校验：`python -B score_exam.py --verify`
- 提交评分：`python -B score_exam.py --board ID --pcb FILE --elapsed-s SECONDS --out NEW_DIR`
- 人类原板复评：`python -B score_exam.py --board ID --pcb HUMAN_PCB --reference-replay --out NEW_DIR`

[人类基线](human_baseline_v1_5.csv) · [逐板审计](v15_case_audit.csv) · [难度分层](difficulty_stratification.csv) · [家族聚类](family_clusters.json) · [Dev 轻量验证集](subsets/dev.json) · [多基线区分度实测](baseline_discrimination_v1_5.csv)
