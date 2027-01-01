"""Validate signed evidence, Pi/gateway calls and the original tournament tables."""
import argparse
import hashlib
from datetime import datetime
from pathlib import Path

from attempt import binding, c, load_receipt, load_start, publish
from build_tasks import AGENT, VERIFIER, HERE, RUNS
from gateway import server as gateway
from gateway.server import TOOLS, FIELDS, redact
import tournament
from evaluate17 import hashes


def match_usage(row, step, usage):
    # Harbor 0.32.0 counts both cache reads and writes in prompt_tokens.
    metrics = step["metrics"]
    extra = metrics["extra"]
    values = dict(input=usage["input"] + usage["cacheRead"] + usage["cacheWrite"],
                  output=usage["output"], cached=usage["cacheRead"], reasoning=usage.get("reasoning", 0))
    c.require(values == dict(input=metrics["prompt_tokens"], output=metrics["completion_tokens"],
                             cached=metrics["cached_tokens"], reasoning=extra["reasoning_tokens"])
              and usage["cacheWrite"] == extra["cache_write_tokens"]
              and usage["totalTokens"] == extra["pi_total_tokens"], "Pi and ATIF usage mismatch")
    for key, value in row["usage"].items():
        c.require(key in FIELDS and (value is None or type(value) is int and value >= 0 and value == values[key]),
                  "Pi and gateway usage mismatch")


def calls(rows, trajectory, cfg, submitted=True, *, session, events):
    c.require(trajectory["schema_version"] == "ATIF-v1.7" and trajectory["agent"]["version"] == "1.3.0",
              "wrong trajectory format or agent")
    legacy = cfg["compaction"] is False
    kinds = [r.get("kind", "turn" if legacy else None) for r in rows]
    turn_rows = [r for r, kind in zip(rows, kinds) if kind == "turn"]
    compaction_rows = [r for r, kind in zip(rows, kinds) if kind == "compaction"]
    c.require(turn_rows and len(rows) == len(turn_rows) + len(compaction_rows)
              and (not compaction_rows or cfg["compaction"] == gateway.COMPACTION), "unexpected request kind")
    inputs = [r["usage"]["input"] for r in rows if r["usage"]["input"] is not None]
    c.require(inputs and all(type(n) is int and 0 <= n <= cfg["context"] for n in inputs)
              and all(r.get("context_exceeded", False if legacy else None) is False for r in rows), "context window exceeded")

    # Preserve global order as well as 1:1 counts. ATIF labels compactions as agent
    # steps with pi_event_type=compaction, not as assistant messages.
    entries = [e for e in session if e["type"] == "compaction" or
               (e["type"] == "message" and e["message"]["role"] == "assistant")]
    if entries and entries[-1].get("message", {}).get("errorMessage") == "This operation was aborted":
        sentinel = entries.pop()["message"]
        c.require(submitted and not sentinel["content"] and not sentinel.get("responseId")
                  and sentinel["usage"]["totalTokens"] == 0, "unexpected abort")
    steps = [s for s in trajectory["steps"] if s["source"] == "agent"]
    compact_events = [e for e in events if e["type"] in ("compaction_start", "compaction_end")]
    c.require(len(rows) == len(steps) == len(entries)
              and len(compaction_rows) == sum(e["type"] == "compaction" for e in entries)
              and len(compact_events) == 2 * len(compaction_rows), "unexplained LLM calls")
    c.require(not any(e["type"] == "branch_summary" for e in session), "unexpected branch summary")
    edits = [e for e in session if e["type"] == "context_edit"]
    used, recovered, completed = [], [], []
    compact_index = 0
    for index, (r, kind, step, entry) in enumerate(zip(rows, kinds, steps, entries, strict=True)):
        c.require(r["seq"] == index + 1 and r["requested_model"] in [cfg["model"], *cfg.get("aliases", [])]
                  and step["model_name"] == "harbor-endpoint/" + cfg["model"]
                  and step.get("llm_call_count") == 1, "model or call count mismatch")
        duration = (datetime.fromisoformat(r["ended_at"]) - datetime.fromisoformat(r["started_at"])).total_seconds()
        c.require(r["latency_s"] >= 0 and abs(duration - r["latency_s"]) < 0.1, "invalid audit timing")
        extra = step["extra"]
        summary = kind == "compaction"
        c.require(extra["pi_event_id"] == entry["id"] and extra.get("pi_event_type") == (
            "compaction" if summary else None) and entry["type"] == ("compaction" if summary else "message"),
            "Pi call order mismatch")
        if summary:
            c.require(r["tools"] == [] and not step.get("tool_calls") and r["system_sha256"] == gateway.SUMMARY_SHA
                      and entry.get("fromHook") is False and not extra["from_hook"]
                      and step["message"] == entry["summary"].strip() and extra["tokens_before"] == entry["tokensBefore"],
                      "compaction drift")
            start, end = compact_events[compact_index:compact_index + 2]
            compact_index += 2
            retry = index > 0 and rows[index - 1]["blocked_reason"] == "upstream_context_overflow"
            c.require(start["type"] == "compaction_start" and end["type"] == "compaction_end"
                      and start["reason"] == end["reason"] == ("overflow" if retry else "threshold")
                      and end["aborted"] is False and end["willRetry"] is retry
                      and all(end["result"][k] == entry[k] for k in
                              ("summary", "firstKeptEntryId", "tokensBefore", "details", "usage")),
                      "Pi compaction events drift")
            payload = entry
        else:
            payload = entry["message"]
            c.require(sorted(r["tools"]) == sorted(TOOLS) and r["system_sha256"] == gateway.AGENT_SHA
                      and payload["model"] == cfg["model"] and payload["provider"] == "harbor-endpoint"
                      and payload["thinkingLevel"] == cfg["effort"], "tool, prompt or model drift")
            names = [t["function_name"] for t in step.get("tool_calls", [])]
            c.require(names == [b["name"] for b in payload["content"] if b["type"] == "toolCall"],
                      "Pi tool calls drift")
            used.extend(names)
        match_usage(r, step, payload["usage"])
        if r["blocked_reason"] == "upstream_context_overflow":
            # Pi keeps the failed zero-usage assistant in ATIF, omits it via a
            # context_edit, then compacts and continues. No other 4xx is excused.
            c.require(not summary and not legacy and r["http_status"] == r["upstream_status"] == 400
                      and r["returned_model"] is None and r["usage"] == dict.fromkeys(FIELDS)
                      and payload.get("stopReason") == "error" and not payload["content"]
                      and "prompt is too long" in payload.get("errorMessage", "")
                      and payload["usage"]["totalTokens"] == 0 and kinds[index+1:index+3] == ["compaction", "turn"],
                      "unexplained overflow")
            recovered.append(entry["id"])
            continue
        c.require(r["http_status"] == 200 and r["blocked_reason"] is None
                  and (legacy or r["upstream_status"] == 200)
                  and r["returned_model"] in [cfg["model"], *cfg["snapshots"]]
                  and (not extra.get("response_model") or extra["response_model"] == r["returned_model"]),
                  "blocked, failed or wrong-model request")
        c.require(r["usage"]["input"] is not None and r["usage"]["output"] is not None, "missing usage")
        completed.append(r)
    c.require([e["targetId"] for e in edits] == recovered and all(e["replacement"] is None for e in edits),
              "unexplained context edits")
    c.require(set(used) <= set(TOOLS), "unexpected Pi tool")
    if submitted:
        c.require(used.count("submit_pcb") == 1 and used[-1] == "submit_pcb" and kinds[-1] == "turn",
                  "expected exactly one final submit_pcb")
    totals = {key: sum(r["usage"][key] for r in completed) if all(r["usage"][key] is not None for r in completed)
              else None for key in FIELDS}
    return dict(requests=len(rows), tools=turn_rows[0]["tools"], used=sorted(set(used)),
                compactions=len(compaction_rows), compaction_calls=len(compaction_rows),
                compaction_system_sha256=gateway.SUMMARY_SHA if compaction_rows else None,
                context_window=cfg["context"], max_input_tokens=max(inputs), overflow_recoveries=len(recovered),
                system_sha256=turn_rows[0]["system_sha256"], usage=totals)


def check_calls(root, case, cfg, submitted=True):
    control = root / "control" / case
    trial = root / "trials" / ("pcb-" + case)
    audit = control / "gateway_audit.jsonl"
    rows = [c.parse(line) for line in audit.read_text(encoding="utf8").splitlines()]
    runtime = c.opened("runtime", c.read(control / "runtime.json"))
    c.require(runtime["audit_sha"] == c.sha(audit) and runtime["revoked"], "invalid gateway evidence")
    for path in [audit, *trial.rglob("*")]:
        if path.is_file():
            raw = path.read_bytes()
            try:
                data = raw.decode("utf8").replace('"apiKey": "$PCB_GATEWAY_TOKEN"', "")
            except UnicodeDecodeError:
                # Scan binary artifacts too. Preserve high bytes as non-word boundaries for ASCII tokens.
                data = raw.decode("ascii", errors="surrogateescape")
            c.require(redact(data) == data, "sensitive log content")
    agent = trial / "agent"
    trajectory = c.read(agent / "trajectory.json")
    session = [c.parse(line) for line in (agent / "pi/sessions/session.jsonl").read_text(encoding="utf8").splitlines()]
    events = [c.parse(line) for line in (agent / "pi.txt").read_text(encoding="utf8").splitlines()
              if line.startswith("{")]
    messages = [e["message"] for e in session if e["type"] == "message"]
    c.require(messages == [e["message"] for e in events if e["type"] == "message_end"]
              and [e["type"] for e in session if e["type"] in ("message", "compaction")] ==
              [e["type"].removesuffix("_end") for e in events if e["type"] in ("message_end", "compaction_end")],
              "Pi events drift")
    report = calls(rows, trajectory, cfg, submitted, session=session, events=events)
    actual = c.read(trial / "result.json")
    c.require(actual["exception_info"] is None and actual["verifier_environment_mode"] == "separate"
              and actual["agent_info"]["version"] == "1.3.0", "Harbor failure or shared verifier")
    for key, field, metric in (("input", "n_input_tokens", "total_prompt_tokens"),
                               ("output", "n_output_tokens", "total_completion_tokens"),
                               ("cached", "n_cache_tokens", "total_cached_tokens")):
        total = report["usage"][key]
        c.require(total is None or total == actual["agent_result"][field] == trajectory["final_metrics"][metric],
                  "Harbor token mismatch")
    reasoning = report["usage"]["reasoning"]
    c.require(reasoning is None or reasoning == trajectory["final_metrics"]["extra"]["reasoning_tokens"],
              "Harbor reasoning mismatch")
    system = messages[0]
    text = "\n\n".join(v for v in [system["content"], *system["sections"].values()] if v)
    c.require(hashlib.sha256(text.encode()).hexdigest() == report["system_sha256"]
              and [t["name"] for t in system["toolsAdded"]] == report["tools"], "system prompt or tools mismatch")
    prompt = (agent / "prompt.md").read_text(encoding="utf8")
    c.require(prompt == (root / "tasks" / case / "instruction.md").read_text(encoding="utf8")
              and messages[1]["content"][0]["text"] == prompt.strip(), "prompt drift")
    c.require([e["thinkingLevel"] for e in session if e["type"] == "thinking_level_change"] == [cfg["effort"]]
              and [e["modelId"] for e in session if e["type"] == "model_change"] == [cfg["model"]],
              "model settings drift")
    if messages[-1].get("errorMessage") == "This operation was aborted":
        messages.pop()  # empty local sentinel already checked in calls()
    accepted = [m for m in messages if m.get("toolName") == "submit_pcb" and not m["isError"]]
    c.require(len(accepted) == int(submitted), "submission count mismatch")
    if submitted:
        final, = accepted
        c.require(final == messages[-1] and final["details"]["attempt_id"] == runtime["attempt_id"],
                  "no accepted tool result")
        report["submission"] = final["details"]
    return report


def reconcile(root):
    root = root.resolve()
    c.require(root.is_relative_to(RUNS.resolve()), "run must be under harbor/.runs")
    c.DB = root / "private"
    plan = c.opened("tournament", c.read(root / "plan/plan.json"))
    ranking = c.opened("ranking", c.read(root / "plan/ranking.json"))
    cfg = c.read(root / "frozen.json")
    c.require(ranking["plan_sha"] == c.digest(plan) and plan["methods"][0]["config_sha"] == c.digest(cfg),
              "plan/config mismatch")
    c.require(cfg["images"] == c.read(HERE / "docker/images.json"), "image digest mismatch")
    c.require((cfg["harbor"], cfg["pi"], cfg["network"], cfg["memory"], cfg["swap"], cfg["budget_s"])
              == ("0.32.0", "1.3.0", "none", 8589934592, 0, 3600)
              and cfg["tools"] == list(TOOLS) and cfg["retry"] is False
              and type(cfg["context"]) is int and cfg["context"] > 0, "protocol drift")
    if cfg["compaction"] is not False:
        gateway.validate_context(cfg["context"])
        c.require(c.digest(cfg["compaction"]) == c.digest(gateway.COMPACTION)
                  and cfg["system_sha256"] == gateway.AGENT_SHA and cfg["compaction_system_sha256"] == gateway.SUMMARY_SHA
                  and cfg["max_output"] == 16384 and cfg["effort"] in ("medium", "high"), "Pi policy drift")
    for path, sha in cfg["files"].items():
        c.require(c.sha(root / path) == sha, "task file drift")
    reports = []
    observations = {}
    for board in plan["cases"]:
        case = board["id"]
        seed, = plan["seeds"]
        slot = root / "plan/attempts/pi" / case / str(seed)
        start = load_start(slot, binding(plan, "pi", case, seed))
        receipt = load_receipt(slot, start)
        control = root / "control" / case
        runtime = c.opened("runtime", c.read(control / "runtime.json"))
        c.require(runtime["attempt_id"] == start["attempt_id"]
                  and runtime["images"][AGENT] == [cfg["images"][AGENT]["image_id"], "none", "8589934592", "8589934592"]
                  and runtime["images"][VERIFIER][:2] == [cfg["images"][VERIFIER]["image_id"], "none"],
                  "runtime identity mismatch")
        _, identity, task_sha = c.verify_task(root / "catalog" / case)
        c.require(case != "59" and task_sha == board["task_sha"] and not identity["quarantine"], "task mismatch")
        c.require({p.name: c.sha(p) for p in (control / "public").iterdir()} ==
                  {k[5:]: v for k, v in identity["files"].items() if k.startswith("exam/")}, "public exam mismatch")
        trial = root / "trials" / ("pcb-" + case)
        reward = c.read(trial / "verifier/reward.json")
        outcome = c.opened("attempt", c.read(slot / "outcome.json"))
        vector = c.index(ranking["slots"]["pi"], "id")[case]
        state = outcome["state"]
        c.require(reward["status"] == state == vector["attempt"] and reward["elapsed_s"] == outcome["elapsed_s"]
                  and all(outcome[k] == v for k, v in start.items() if k != "start_ns"), "outcome mismatch")
        c.require(c.read(trial / "result.json")["verifier_result"]["rewards"] ==
                  {k: v for k, v in reward.items() if c.numeric(v)}, "Harbor reward mismatch")
        report = check_calls(root, case, cfg, submitted=bool(receipt))
        if receipt:
            c.require(report.pop("submission") == {k: receipt[k] for k in ("attempt_id", "elapsed_s", "submitted_sha")}
                      and receipt["elapsed_s"] == reward["elapsed_s"]
                      and receipt["submitted_sha"] == reward["submitted_sha"], "Pi receipt mismatch")
        reports.append(dict(case=case, **reward, **report))
        if state != "SCORED":
            c.require((state == "REJECTED_SUBMISSION" if receipt else
                       state in ("MISSING", "TIMEOUT", "ROUTER_FAILURE") and reward["submitted_sha"] is None)
                      and reward["cp"] == reward["hs_score"] == 0, "unresolved or inconsistent failure")
            observations[case, seed] = (state, None)
            continue
        c.require(receipt and runtime["exit_code"] == 0, "scored slot missing clean submission")
        score = slot / "score"
        c.require(c.opened("origin", c.read(score / "origin.json")) == receipt, "score origin mismatch")
        evidence = c.opened("evaluation", c.read(score / "receipt.json"))
        c.require(evidence["submitted_sha"] == receipt["submitted_sha"] == c.sha(score / "supplied.kicad_pcb")
                  and evidence["engine_sha"] == plan["engine_sha"] and evidence["task_sha"] == board["task_sha"],
                  "evaluation mismatch")
        c.require(evidence["inventory"] == hashes(score), "score evidence drift")
        result = c.read(score / "result.json")
        c.require(receipt["elapsed_s"] == result["L1"]["elapsed_s"]
                  and reward["cp"] == vector["cp"] == int(result["L1"]["official_entry"])
                  and reward["geometry_cp"] == result["L1"]["geometry_CP"]
                  and reward["rout"] == result["L1"]["Rout"] and reward["hs_upper"] == result["HS-Upper"]
                  and reward["hs_score"] == result["HS-Score"] == vector.get("HS-Score", result["HS-Score"]),
                  "reward/score/ranking mismatch")
        observations[case, seed] = ("SCORED", result)
    vectors = tournament.vector(plan, observations)
    c.require(ranking["slots"] == {"pi": vectors}, "ranking slot mismatch")
    paper, = c.rows(root / "plan/paper.csv")
    leaderboard, = c.rows(root / "plan/leaderboard.csv")
    summary, = ranking["summary"]
    c.require(paper["method"] == summary["method"] == leaderboard["method"] == "pi"
              and not list(c.rows(root / "plan/pairs.csv")) and not ranking["pairs"], "method mismatch")
    for column, field, key in (("HS-Score", "HS-Score", "B_lo"), ("HS-Upper", "HS-Upper", "B_hi"),
                               ("CP", "cp", "cp"), ("Rout", "Rout", "Rout")):
        value = tournament.macro(vectors, key)
        c.require(summary[field] == value and leaderboard[field] == paper[column] ==
                  ("" if value is None else str(value)), "paper mismatch")
    publish(root / "reconciliation.json", c.seal("reconciliation", reports), replace=True)
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    print(c.jdump(reconcile(parser.parse_args().run)))
