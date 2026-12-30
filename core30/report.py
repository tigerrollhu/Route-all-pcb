"""Read-only view of v1.7.6 decisions and Core30 worker telemetry.

The tournament owns verification, results and pairwise decisions. This module
does not load signing keys, run a scorer, or promote a checkpoint to a submission.
"""

import csv
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from statistics import mean, stdev

METRICS = ("Pair-Skew", "UCL-Max", "DQ-Mar", "CA-Mar", "Ref-Max", "XT-L")
TOKENS = ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_tokens")
TELEMETRY = ("turns", "tool_calls", "model_s", "tools_s", "fr_calls", "fr_returned",
             "python_calls", "drc_calls", "format_errors", "retries", "usage_partial")
# A submission that breaks the rules (moved part, foreign copper) is a finished attempt worth 0. It does not stop the batch.
# UNSCORABLE and INTERRUPTED are set by the organiser with a written reason, see run.py rescore --close.
TERMINAL = {"SCORED", "TIMEOUT", "MISSING", "ROUTER_FAILURE", "EXECUTION_ERROR", "REJECTED_SUBMISSION", "UNSCORABLE", "INTERRUPTED"}
MAIN = ("cp", "Rout", "HS-Score", "HS-Upper", "WL", "Via", "WL_Via_boards")


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _csv(path, rows, columns=None):
    keys = columns or list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, keys)
        writer.writeheader()
        writer.writerows(rows)


def _macro(rows, key):
    """Average within board, within family, then across families."""
    families = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if row.get(key) is not None:
            families[row["family"]][row["board"]].append(row[key])
    if families:
        return mean(mean(mean(vals) for vals in boards.values()) for boards in families.values())


def _attempt(run_dir, model, phase, board, seed, family):
    method = model["id"]
    folder = run_dir / phase / "attempts" / method / board / str(seed)
    # A process killed at the time limit may not have written a complete summary.
    try:
        worker = _read(folder / "worker" / "summary.json")
    except (FileNotFoundError, json.JSONDecodeError):
        worker = {}
    row = dict(phase=phase, method=method, model=model["model"], channel=model["channel"],
               reasoning=model["reasoning"], board=board, family=family, seed=seed,
               state="NO_OUTCOME" if folder.exists() else "NOT_STARTED",
               worker_status=worker.get("status"), success=None, CP=None,
               elapsed_s=None, task_sha=None, submitted_sha=None)
    row.update({key: worker.get(key) for key in TELEMETRY})
    row.update({key: (worker.get("usage") or {}).get(key) for key in TOKENS})
    path = folder / "outcome.json"
    if not path.exists():
        return row
    try:
        record = _read(path)["record"]
        if (record["method"], record["id"], record["seed"]) != (method, board, seed):
            raise ValueError("wrong slot")
        row.update(state=record["state"], elapsed_s=record["elapsed_s"],
                   task_sha=record["task_sha"], plan_sha=record["plan_sha"])
        if row["state"] not in TERMINAL:
            return row
        if row["state"] != "SCORED":
            row.update(success=0, **{"Rout": 0, "HS-Score": 0, "HS-Upper": 0})
            return row
        score = _read(folder / "score" / "result.json")
        if (score["id"], score["task_sha"], score["sample"], score["family_id"]) != (
                board, row["task_sha"], f"{method}/{board}/{seed}", family):
            raise ValueError("score does not match the planned attempt")
        l1, track = score["L1"], score["tracks"]["B"]
        passed = int(l1["official_entry"])
        row.update(CP=l1["CP"], success=passed, submitted_sha=score["submitted_sha"],
                   **{key: l1.get(key) for key in ("Rout", "unmet_links", "Copper_DRV", "WL", "Via")},
                   **{"HS-Score": track["lo"] if passed else 0,
                      "HS-Upper": track["hi"] if passed else 0})
        for metric in METRICS:
            bounds = track["metrics"].get(metric) or {}
            for side in ("lo", "hi"):
                row[f"{metric}_{side}"] = bounds.get(side)
    except (FileNotFoundError, KeyError, ValueError, TypeError, AttributeError):
        row.update(state="REVIEW", success=None, CP=None)
    return row


def _ranking(folder, attempts):
    """Never display a stale ranking or the official missing-slot zeros as finished runs."""
    if any(row["state"] not in TERMINAL for row in attempts):
        return None
    path = folder / "ranking.json"
    if not path.is_file():
        return None
    rank = _read(path)["record"]
    slots = {(method, slot["id"], slot["seed"]): slot
             for method, vector in rank["slots"].items() for slot in vector}
    if len(slots) != len(attempts):
        raise ValueError(f"{path} 与当前计划的测试数量不同，请复核后重新生成官方排名")
    for row in attempts:
        slot = slots.get((row["method"], row["board"], row["seed"]))
        if (not slot or row["plan_sha"] != rank["plan_sha"] or
                (slot["attempt"], slot["cp"], slot["family"]) !=
                (row["state"], row["success"], row["family"]) or
                any(key in slot and slot[key] != row[key] for key in ("Rout", "HS-Score", "HS-Upper"))):
            raise ValueError(f"{path} 与逐题记录不一致，请复核后重新生成官方排名")
    return rank


def _leaders(main, rank):
    official = {item["method"]: item for item in rank["summary"]} if rank else {}
    for method, rows in main.items():
        summary = official[method] if rank else {}
        first = rows[0]
        ended = [row for row in rows if row["state"] in TERMINAL]
        result = {k: first[k] for k in ("method", "model", "channel", "reasoning")}
        result.update(planned=len(rows), finished=len(ended),
                      not_started=sum(row["state"] == "NOT_STARTED" for row in rows),
                      no_outcome=sum(row["state"] == "NO_OUTCOME" for row in rows),
                      review=sum(row["state"] not in TERMINAL | {"NOT_STARTED", "NO_OUTCOME"}
                                 for row in rows),
                      scored=sum(row["state"] == "SCORED" for row in rows),
                      passed=sum(row["success"] for row in ended),
                      timeout=sum(row["state"] == "TIMEOUT" for row in rows),
                      rejected=sum(row["state"] == "REJECTED_SUBMISSION" for row in rows),
                      **{key: summary.get(key) for key in MAIN})
        # Missing and lower-bound values are not cash costs or complete totals.
        for key in ("elapsed_s", "model_s", "tools_s", "tool_calls", "turns",
                    "fr_calls", "fr_returned", *TOKENS):
            values = [r[key] for r in ended if r[key] is not None]
            result[key + "_observed"] = sum(values) if values else None
            result[key + "_n"] = len(values)
        result["partial_usage_n"] = sum(bool(r["usage_partial"]) for r in ended)
        result["worker_statuses"] = json.dumps(Counter(
            r["worker_status"] for r in rows if r["worker_status"]), sort_keys=True)
        yield result


def _paired(main, rank):
    pairs, details = [], []
    decisions = {(p["left"], p["right"]): p for p in rank["pairs"]} if rank else {}
    for left, right in combinations(main, 2):
        common = []
        counts = Counter()
        for a, b in zip(main[left], main[right], strict=True):
            if a["success"] is None or b["success"] is None:
                continue
            if a["task_sha"] != b["task_sha"]:
                raise ValueError(f"{a['board']} 的模型间题面摘要不一致")
            counts[a["success"], b["success"]] += 1
            if a["success"] and b["success"]:
                common.append((a, b))
        decision = decisions.get((left, right), {})
        pairs.append(dict(left=left, right=right, planned=len(main[left]), finished=counts.total(),
                          both=counts[1, 1], left_only=counts[1, 0], right_only=counts[0, 1],
                          neither=counts[0, 0], order=decision.get("order"),
                          deciding_stage=decision.get("deciding_stage")))
        for metric in METRICS:
            matched = [(a, b) for a, b in common
                       if all(r[metric + "_lo"] is not None for r in (a, b))]
            item = dict(left=left, right=right, metric=metric, slots=len(matched),
                        boards=len({a["board"] for a, _ in matched}),
                        families=len({a["family"] for a, _ in matched}))
            for i, name in enumerate(("left", "right")):
                for side in ("lo", "hi"):
                    item[name + "_" + side] = _macro((p[i] for p in matched), metric + "_" + side)
            details.append(item)
    return pairs, details


def _stability(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["method"], row["board"]].append(row)
    for (method, board), samples in groups.items():
        if len(samples) < 2:
            continue
        if len({r["task_sha"] for r in samples if r["task_sha"]}) > 1:
            raise ValueError(f"{board} 的主测和复测题面摘要不一致")
        done = [r for r in samples if r["success"] is not None]
        passed = sum(r["success"] for r in done)
        complete = len(done) == len(samples)
        consistent = complete and passed == len(samples)
        scores = [r.get("HS-Score") for r in samples]
        yield dict(method=method, board=board, family=samples[0]["family"],
                   planned=len(samples), finished=len(done), passed=passed,
                   pass_rate=passed / len(samples) if complete else None,
                   any_pass=int(passed > 0) if complete else None,
                   all_pass=int(consistent) if complete else None,
                   hs_score_stdev=stdev(scores) if consistent and None not in scores else None)


def _details(rows):
    """The six high-speed metrics of every scored attempt, complete or not. They stay out of the main table."""
    for row in rows:
        for metric in METRICS:
            if row.get(metric + "_lo") is not None:
                yield dict(phase=row["phase"], method=row["method"], board=row["board"], family=row["family"], seed=row["seed"],
                           cp=row["success"], metric=metric, lo=row[metric + "_lo"], hi=row[metric + "_hi"])


def _fmt(number, spec=".2f"):
    return "—" if number is None else format(number, spec)


def write_report(run_dir: Path, plan: dict) -> Path:
    """Write current evidence for any plan size, including interrupted batches."""
    target = run_dir / "report"
    target.mkdir(exist_ok=True)
    rows = []
    main = defaultdict(list)
    for phase in ("main", "repeat"):
        batch = plan.get(phase)
        if not batch:
            continue
        for model in plan["models"]:
            for board in batch["boards"]:
                for seed in batch["seeds"]:
                    row = _attempt(run_dir, model, phase, board, seed, plan["families"][board])
                    rows.append(row)
                    if phase == "main":
                        main[model["id"]].append(row)
    rank = _ranking(run_dir / "main", [r for r in rows if r["phase"] == "main"])
    leaders = list(_leaders(main, rank))
    if rank:
        # Best first by the one score that also decides the pairs; equal scores keep the order of the configuration.
        leaders.sort(key=lambda r: -(r["HS-Score"] if r["HS-Score"] is not None else -1))
    pairs, metrics = _paired(main, rank)
    stability = list(_stability(rows))
    _csv(target / "attempts.csv", rows)
    _csv(target / "leaderboard.csv", leaders)
    _csv(target / "pairs.csv", pairs,
         "left right planned finished both left_only right_only neither order deciding_stage".split())
    _csv(target / "common_metrics.csv", metrics,
         "left right metric slots boards families left_lo left_hi right_lo right_hi".split())
    _csv(target / "metrics_detail.csv", _details(rows), "phase method board family seed cp metric lo hi".split())
    _csv(target / "stability.csv", stability,
         "method board family planned finished passed pass_rate any_pass all_pass hs_score_stdev".split())
    report = [
        f"# Core30 · {plan['name']}", "",
        *(["**离线合成演示。使用固定动作验证流程，未调用真实模型，不计入正式成绩。**", ""]
          if plan.get("demo") else []),
        *(["**真实模型接入验证。使用合成练习板，不计入正式成绩。**", ""]
          if plan.get("exercise") else []),
        ("主表引用[控制器判决](../main/ranking.json)，按 HS-Score 从高到低排列，没布通的板按 0 分计。胜负见[同板对照](pairs.csv)，判定用同一个分数。"
         if rank else "**仅展示进度。** 主测未全部结束、存在待复核记录或尚无官方排名。"), "",
        "| 模型 ID | 型号 | 接入 | 推理 | 已结束 / 计划 | 通过 | CP | Rout | HS-Score | HS-Upper | WL（只算布通的板） | Via（只算布通的板） |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in leaders:
        report.append(f"| {row['method']} | {row['model']} | {row['channel']} | {row['reasoning']} | "
                      f"{row['finished']} / {row['planned']} | {row['passed']} | "
                      f"{_fmt(row['cp'], '.2%')} | {_fmt(row['Rout'])} | {_fmt(row['HS-Score'])} | {_fmt(row['HS-Upper'])} | "
                      f"{_fmt(row['WL'])} | {_fmt(row['Via'])} |")
    report.extend(["", "## 重复运行", ""])
    if stability:
        for method in main:
            group = [r for r in stability if r["method"] == method]
            completed = [r for r in group if r["all_pass"] is not None]
            hist = Counter((r["passed"], r["planned"]) for r in completed)
            freq = "，".join(f"{k}/{n} 通过 {v} 板" for (k, n), v in sorted(hist.items()))
            report.append(f"- {method} 已完成 {len(completed)}/{len(group)} 块板的全部重复。{freq}")
        report += ["", "[逐板稳定性](stability.csv) 合并同板主测与追加运行，未齐全的板暂不计算比例。"
                   "高速分标准差只统计每次都通过的板，不能外推到未复测的板。"]
    else:
        report.append("本批次没有重复运行。")
    report += [
        "", "## 阅读说明", "",
        "- [逐次记录](attempts.csv) 保留全部计划位置。NOT_STARTED 为未启动，NO_OUTCOME 为已有目录但无终态，"
        "其余待复核记录不直接判失败。正式超时和未交卷计入分母，未实测的 CP 留空。",
        "- [主表和资源](leaderboard.csv) 仅使用 main。追加复测不替换原成绩。"
        "资源列为已结束试次的观测合计，_n 为可用次数。缺失留空，partial_usage_n 标记用量不完整的次数。"
        "缓存和推理 Token 不重复相加，用量不能直接视为账单。",
        "- CP 是家族等权完成率，Rout 是家族等权连通率（%），Rout 只展示，不参与排名。"
        "WL 是每个网络的平均线长（mm），Via 是每个网络的平均过孔数，两项只在布通的板上取平均，"
        "各方法布通的板不同，不能直接比大小，板数见主表 CSV 的 WL_Via_boards。",
        "- REJECTED_SUBMISSION 是违规答卷（动了元件或给无关网络加铜），只有这一次计 0 分，不影响其他试次。",
        "- UNSCORABLE 是评分器至少失败两次、INTERRUPTED 是没有收到答卷就中断的试次，由组织者写明原因后关闭，计 0 分。",
        "- [六项指标明细](metrics_detail.csv) 逐板列出高速六项的信用上下界，含没布通的板，不进主表。",
        "- [同板对照](pairs.csv) 只统计两方都已结束的主测试次。"
        "[六项指标](common_metrics.csv) 在双方同板同次合法完成、该项均适用时按家族等权统计信用上下界。"
        "没有共同样本时不比较质量。进度阶段的明细仅供诊断。",
    ]
    path = target / "README.md"
    path.write_text("\n".join(report) + "\n", encoding="utf-8")
    return path
