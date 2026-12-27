"""Optional, post-run snapshot diagnostics. Never run a model or replay its code."""

import csv
import hashlib
import json
import mmap
import re
import subprocess
import sys
import tempfile
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

BENCH = Path(__file__).resolve().parents[1] / "for_score/benchmark_v1.7.4"
TOKEN = re.compile(rb'"(?:[^"\\]++|\\.)*+"|[()]|[^()\s"]++')


def _copper(path):
    """Count exact top-level KiCad segments and vias, ignoring IDs and direction."""
    nets, segments, vias = {}, Counter(), Counter()
    depth = arcs = 0
    with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        for match in TOKEN.finditer(data):
            token = match[0]
            if token == b"(":
                depth += 1
                if depth == 2:
                    header, fields = [], {}
                elif depth == 3:
                    field = []
            elif token == b")":
                if depth == 3 and field:
                    fields[field[0]] = tuple(field[1:])
                if depth == 2 and header:
                    kind = header[0]
                    if kind == b"net" and len(header) >= 3:
                        nets[header[1]] = header[2]
                    elif kind in (b"segment", b"via"):
                        net = fields[b"net"][0]
                        if not net.startswith(b'"') and net != b"0":
                            net = nets[net]
                        if kind == b"segment":
                            ends = sorted((_numbers(fields[b"start"]), _numbers(fields[b"end"])))
                            segments[net, fields[b"layer"], _numbers(fields[b"width"]), *ends] += 1
                        else:
                            vias[net, tuple(header[1:]), _numbers(fields[b"at"]),
                                 _numbers(fields[b"size"]), _numbers(fields[b"drill"]),
                                 tuple(sorted(fields[b"layers"]))] += 1
                    elif kind == b"arc":
                        arcs += 1
                depth -= 1
            elif depth == 2:
                header.append(token)
            elif depth == 3:
                field.append(token)
    if depth != 0:
        raise ValueError("Invalid KiCad expression")
    return segments, vias, arcs


def _numbers(fields):
    return tuple(Decimal(value.decode("ascii")) for value in fields)


def _retention(raw, final):
    before, after = _copper(raw), _copper(final)
    out = dict(raw_arcs_excluded=before[2], final_arcs_excluded=after[2])
    for i, kind in enumerate(("segments", "vias")):
        initial = before[i].total()
        retained = (before[i] & after[i]).total()
        out["raw_" + kind] = initial
        out["final_" + kind] = after[i].total()
        out["retained_" + kind] = retained
        out[kind + "_retained_fraction"] = retained / initial if initial else None
    return out


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _verified(path, sha, run):
    if not re.fullmatch("[a-f0-9]{64}", sha) or path.resolve() != path or not path.is_relative_to(run):
        raise ValueError("无效的过程稿路径或摘要")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
            raise ValueError(f"过程稿内容与摘要不符：{path}")
    return path


def _inspection(folder, board, source, sha):
    """Explicit opt-in only. Each invocation writes to a new inspection job."""
    case = "examples/compiled" if board == "unseen_demo" else board
    if not folder.is_relative_to(BENCH / "runs") or not re.fullmatch(r"[a-zA-Z0-9_-]+", board):
        raise ValueError("只能在冻结评测目录中复核")
    job = Path(tempfile.mkdtemp(prefix="check_", dir=folder)) / "inspection"
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(BENCH / "bench.py"), "score",
           "--case", case, "--pcb", str(source), "--out", str(job)]
    with (job.parent / "check.log").open("xb") as log:
        subprocess.run(cmd, cwd=BENCH, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                       timeout=5400, check=True)
    score = _read(job / "result.json")
    if score["kind"] != "inspection" or score["submitted_sha"] != sha or score["id"] != board:
        raise ValueError("过程复核回执与输入不符")
    return score


def _stages(slot, run, outcome):
    worker = slot / "worker"
    stages = []
    submit = None
    trace = worker / "trace.jsonl"
    if trace.is_file():
        with trace.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    if not line.endswith("\n"):  # timeout while writing the final line
                        break
                    raise
                if event.get("event") == "submit":
                    submit = event
                if event.get("event") != "result" or event.get("action") not in ("freerouting", "drc"):
                    continue
                info = event["result"]
                row = dict(stage=event["action"], turn=event["turn"], worker_s=event["elapsed_s"],
                           ok=info["ok"])
                if row["ok"]:
                    sha = info["pcb_sha256"]
                    path = worker / "lab" / "snapshots" / (sha + ".kicad_pcb")
                    row.update(sha=sha, file=str(_verified(path, sha, run).relative_to(run)))
                    if row["stage"] == "drc":
                        row.update(drc_unmet=info["unmet"], native_open=info["native_open"],
                                   native_errors=sum(info["error_types"].values()))
                stages.append(row)
    if outcome["state"] == "SCORED":
        score = _read(slot / "score" / "result.json")
        clock = _read(slot / "clock.json")["record"]
        sha = score["submitted_sha"]
        if (not submit or submit["sha256"] != sha or clock["submitted_sha"] != sha
                or score["sample"] != outcome["sample"] or score["task_sha"] != outcome["task_sha"]
                or any(clock[k] != outcome[k] for k in ("sample", "task_sha", "attempt_id"))):
            raise ValueError(f"终稿、动作记录和签收凭据不一致：{slot}")
        path = _verified(slot / "intake.kicad_pcb", sha, run)
        stages.append(dict(stage="received", ok=True, sha=sha, file=str(path.relative_to(run)),
                           turn=submit["turn"], worker_s=submit["elapsed_s"]))
    return stages


def _diagnose(run, slot, rows, board, rescore):
    raw = next((r for r in rows if r["stage"] == "freerouting" and r["ok"]), None)
    final = next((r for r in rows if r["stage"] == "received"), None)
    result = dict(fr_returned=bool(raw), received_scored=bool(final))
    # An explicit DRC only describes the exact board it examined.
    drc = {r["sha"]: r for r in rows if r["stage"] == "drc" and r["ok"]}
    scores = {final["sha"]: _read(slot / "score/result.json")} if final else {}
    for row in rows:
        if not row["ok"]:
            continue
        sha = row["sha"]
        if sha in drc and row["stage"] != "drc":
            row.update({k: drc[sha][k] for k in ("drc_unmet", "native_open", "native_errors")})
        if rescore and sha not in scores:
            try:
                scores[sha] = _inspection(run / "diagnostics", board, run / row["file"], sha)
            except (subprocess.SubprocessError, OSError):
                scores[sha] = None
        if sha in scores and scores[sha] is None:
            row["source"] = "INSPECTION_FAILED"
        if scores.get(sha):
            score = scores[sha]
            row["source"] = "SAME_AS_RECEIVED" if final and final["sha"] == sha else "INSPECTION"
            l1 = score["L1"]
            row.update(geometry_CP=l1["geometry_CP"], unmet_links=l1["unmet_links"],
                       Copper_DRV=l1["Copper_DRV"], error_caps=json.dumps(l1["native"]["error_caps"]),
                       raw_lo=score["tracks"]["B"]["lo"], raw_hi=score["tracks"]["B"]["hi"])
    # Positive values indicate a reduction. Never mix native DRC with the judge's counts.
    if raw and final:
        for key in ("drc_unmet", "native_open", "native_errors", "unmet_links", "Copper_DRV"):
            if key in raw and key in final:
                result[key + "_removed"] = raw[key] - final[key]
        try:
            result.update(_retention(run / raw["file"], run / final["file"]))
        except (IndexError, KeyError, ValueError, InvalidOperation):
            result["retention_status"] = "UNSUPPORTED_GEOMETRY"
        else:
            result["retention_status"] = "MATCHED"
    return result


def _write(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fields.split())
        writer.writeheader()
        writer.writerows(rows)


def analyze(run_dir: Path, plan: dict, *, rescore=False) -> Path:
    run = run_dir.resolve(strict=True)
    out = run / "diagnostics"
    if out.resolve() != out:
        raise ValueError("诊断目录不能为符号链接")
    out.mkdir(exist_ok=True)
    stages, changes = [], []
    for phase in ("main", "repeat"):
        batch = plan.get(phase)
        if not batch:
            continue
        for model in plan["models"]:
            for board in batch["boards"]:
                for seed in batch["seeds"]:
                    method = model["id"]
                    slot = run / phase / "attempts" / method / board / str(seed)
                    path = slot / "outcome.json"
                    if not path.exists():
                        continue
                    outcome = _read(path)["record"]
                    if (outcome["method"], outcome["id"], outcome["seed"]) != (method, board, seed):
                        raise ValueError(f"试次与计划不符：{slot}")
                    tag = dict(phase=phase, method=method, board=board, seed=seed, state=outcome["state"])
                    rows = _stages(slot, run, outcome)
                    changes.append({**tag, **_diagnose(run, slot, rows, board, rescore)})
                    stages.extend({**tag, **item} for item in rows)
    common = "phase method board seed state "
    _write(out / "stages.csv", stages, common +
           "stage turn worker_s ok sha file drc_unmet native_open native_errors "
           "source geometry_CP unmet_links Copper_DRV error_caps raw_lo raw_hi")
    _write(out / "changes.csv", changes, common +
           "fr_returned received_scored drc_unmet_removed native_open_removed native_errors_removed "
           "unmet_links_removed Copper_DRV_removed retention_status raw_segments final_segments "
           "retained_segments segments_retained_fraction raw_vias final_vias retained_vias "
           "vias_retained_fraction raw_arcs_excluded final_arcs_excluded")
    paired = sum(r["fr_returned"] and r["received_scored"] for r in changes)
    failed = sum(r.get("source") == "INSPECTION_FAILED" for r in stages)
    title = "离线合成演示" if plan.get("demo") else "过程诊断"
    mode = "已请求独立复核" if rescore else "仅读取归档记录"
    doc = f"""# Core30 · {title}

{mode}。有终态记录的试次共 {len(changes)} 次，其中 {paired} 次同时取得 FR 原稿和已评分终稿。独立复核失败的阶段记录有 {failed} 条。此处不产生正式 CP，也不替换榜单成绩。

- [阶段记录](stages.csv) 按顺序列出 FR、每次 DRC 和已评分终稿。文件路径相对批次目录，worker_s 从模型循环开始计时。没有同一摘要的检查数据时留空。
- [原稿至终稿](changes.csv) 中 removed 等于初始数减终稿数，正数表示减少。drc_unmet 为自检连接缺口，native_open 为原生开路项，native_errors 为原生错误数。三者不相加。
- geometry_CP、unmet_links、Copper_DRV 和未门控质量区间只取同摘要的独立判卷。SAME_AS_RECEIVED 表示与签收文件相同，INSPECTION 表示单独复核。检查 error_caps 是否截断。未检查的 FR 原稿需要显式使用 --rescore 才可比较裁判口径的差值。
- 保留率按完整对象个数计算，分母为原稿中相应对象数，分母为零时留空。直线要求同网、同层、同宽、端点相同，方向不限。过孔按网名、位置、类型、直径、钻孔和层对匹配。忽略 UUID，重复对象按较小重数计。圆弧另计，不合并共线段。保留率不能代表布线质量。
"""
    result = out / "README.md"
    result.write_text(doc, encoding="utf-8")
    return result
