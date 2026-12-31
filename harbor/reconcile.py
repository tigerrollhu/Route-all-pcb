"""Validate signed evidence, Pi/gateway calls and the original tournament tables."""
import argparse
import hashlib
from datetime import datetime
import re
from pathlib import Path

from attempt import binding, c, load_receipt, load_start, publish
from build_tasks import AGENT, VERIFIER, HERE, RUNS
from gateway.server import TOOLS, FIELDS, redact
import tournament
from evaluate17 import hashes


def calls(rows, trajectory, cfg, submitted=True):
    c.require(trajectory["schema_version"] == "ATIF-v1.7" and trajectory["agent"]["version"] == "1.3.0",
              "wrong trajectory format or agent")
    steps = [s for s in trajectory["steps"] if s["source"] == "agent"]
    c.require(rows and len(rows) == len(steps), "unexplained LLM calls")
    used = []
    for seq, (r, step) in enumerate(zip(rows, steps, strict=True), 1):
        c.require(r["seq"] == seq and r["http_status"] == 200 and r["blocked_reason"] is None,
                  "blocked or failed request")
        duration = (datetime.fromisoformat(r["ended_at"]) - datetime.fromisoformat(r["started_at"])).total_seconds()
        c.require(r["latency_s"] >= 0 and abs(duration - r["latency_s"]) < 0.1, "invalid audit timing")
        c.require(r["requested_model"] in [cfg["model"], *cfg.get("aliases", [])] and r["returned_model"] in
                  [cfg["model"], *cfg["snapshots"]] and step["model_name"] == "harbor-endpoint/" + cfg["model"]
                  and step.get("llm_call_count", 1) == 1, "model or call count mismatch")
        c.require(sorted(r["tools"]) == sorted(TOOLS) and re.fullmatch("[0-9a-f]{64}", r["system_sha256"])
                  and r["system_sha256"] == rows[0]["system_sha256"],
                  "tool or prompt drift")
        c.require(not step.get("extra", {}).get("response_model")
                  or step["extra"]["response_model"] == r["returned_model"], "Pi model mismatch")
        used.extend(t["function_name"] for t in step.get("tool_calls", []))
        for key, metric in (("input", "prompt_tokens"), ("output", "completion_tokens"), ("cached", "cached_tokens")):
            value = r["usage"][key]
            c.require(value is None or step["metrics"].get(metric, 0) == value, "Pi and gateway usage mismatch")
        reasoning = r["usage"]["reasoning"]
        c.require(reasoning is None or reasoning == step["metrics"]["extra"]["reasoning_tokens"],
                  "reasoning tokens mismatch")
    c.require(set(used) <= set(TOOLS), "unexpected Pi tool")
    if submitted:
        c.require(used.count("submit_pcb") == 1 and used[-1] == "submit_pcb",
                  "expected exactly one final submit_pcb")
    totals = {key: sum(r["usage"][key] for r in rows) if all(r["usage"][key] is not None for r in rows)
              else None for key in FIELDS}
    return dict(requests=len(rows), tools=rows[0]["tools"], used=sorted(set(used)),
                system_sha256=rows[0]["system_sha256"], usage=totals)


def check_calls(root, case, cfg, submitted=True):
    control = root / "control" / case
    trial = root / "trials" / ("pcb-" + case)
    audit = control / "gateway_audit.jsonl"
    rows = [c.parse(line) for line in audit.read_text(encoding="utf8").splitlines()]
    runtime = c.opened("runtime", c.read(control / "runtime.json"))
    c.require(runtime["audit_sha"] == c.sha(audit) and runtime["revoked"], "invalid gateway evidence")
    for path in [audit, *trial.rglob("*")]:
        if path.is_file():
            data = path.read_text(encoding="utf8").replace('"apiKey": "$PCB_GATEWAY_TOKEN"', "")
            c.require(redact(data) == data, "sensitive log content")
    agent = trial / "agent"
    trajectory = c.read(agent / "trajectory.json")
    report = calls(rows, trajectory, cfg, submitted)
    actual = c.read(trial / "result.json")
    c.require(actual["exception_info"] is None and actual["verifier_environment_mode"] == "separate"
              and actual["agent_info"]["version"] == "1.3.0", "Harbor failure or shared verifier")
    for key, field, metric in (("input", "n_input_tokens", "total_prompt_tokens"),
                               ("output", "n_output_tokens", "total_completion_tokens"),
                               ("cached", "n_cache_tokens", "total_cached_tokens")):
        total = report["usage"][key]
        c.require(total is None or total == actual["agent_result"][field] == trajectory["final_metrics"][metric],
                  "Harbor token mismatch")
    session = [c.parse(line) for line in (agent / "pi/sessions/session.jsonl").read_text(encoding="utf8").splitlines()]
    messages = [e["message"] for e in session if e["type"] == "message"]
    events = [c.parse(line) for line in (agent / "pi.txt").read_text(encoding="utf8").splitlines()
              if line.startswith("{")]
    c.require(messages == [e["message"] for e in events if e["type"] == "message_end"], "Pi events drift")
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
    # Pi records ctx.abort() after the successful tool as an empty local sentinel.
    if messages[-1].get("errorMessage") == "This operation was aborted":
        sentinel = messages.pop()
        c.require(not sentinel["content"] and not sentinel.get("responseId")
                  and sentinel["usage"]["totalTokens"] == 0, "unexpected abort")
    assistants = [m for m in messages if m["role"] == "assistant"]
    c.require(len(assistants) == len(rows) and all(m["model"] == cfg["model"] for m in assistants),
              "session call mismatch")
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
              and cfg["tools"] == list(TOOLS) and not cfg["compaction"] and not cfg["retry"], "protocol drift")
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
