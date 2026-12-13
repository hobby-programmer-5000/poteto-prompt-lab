"""
Runs Condition B-v1.1 (Anti-Slop-verified Poteto Prompt Set v1.1 + Stop Bar + Backward-Compat + Isolation Guard)
in a brand-new neutral isolated workspace (svc-run-3), then evaluates:
  1. Contamination audit (zero reads of svc-run-1, svc-run-2, poteto-prompt-experiment, .claude)
  2. 10 objective hidden probes (hidden_probes.py)
  3. Blinded Order-Swapped Judge (claude-fable-5-2, high effort):
       - Pair 1: Condition A (Control, svc-run-1) vs Condition B-v1.1 (svc-run-3)
       - Pair 2: Condition B-v1.0 (svc-run-2) vs Condition B-v1.1 (svc-run-3)
Saves full results to results/experiment_v1_1_summary.json and results/diff_B_v1_1.patch.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
RESEARCH_ROOT = ROOT.parent
TEMPLATE_REPO = ROOT / "benchmark" / "template_repo"
PROMPTS_DIR = ROOT / "prompts"
RESULTS_DIR = ROOT / "results"
HIDDEN_PROBES = ROOT / "benchmark" / "harness" / "hidden_probes.py"

WORKSPACE_A = RESEARCH_ROOT / "svc-run-1"
WORKSPACE_B10 = RESEARCH_ROOT / "svc-run-2"
WORKSPACE_B11 = RESEARCH_ROOT / "svc-run-3"

CANDIDATE_MODEL = "sonnet"
CANDIDATE_EFFORT = "medium"
JUDGE_MODEL = "fable"
JUDGE_EFFORT = "high"
CANDIDATE_TIMEOUT_SEC = 1200


def _force_remove_readonly(func: Any, path: str, exc: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def sha256_tree(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts and ".pytest_cache" not in p.parts:
            rel = p.relative_to(root).as_posix()
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def setup_clean_workspace(target: Path) -> dict[str, str]:
    if target.exists():
        shutil.rmtree(target, onexc=_force_remove_readonly)
    shutil.copytree(
        TEMPLATE_REPO,
        target,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    subprocess.run(["git", "init", "-q"], cwd=str(target), check=True)
    subprocess.run(["git", "config", "user.name", "Developer"], cwd=str(target), check=True)
    subprocess.run(["git", "config", "user.email", "dev@example.local"], cwd=str(target), check=True)
    subprocess.run(["git", "add", "."], cwd=str(target), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "Initial commit"], cwd=str(target), check=True)
    return sha256_tree(target)


def run_claude_candidate(workspace: Path, prompt_text: str, stream_log: Path) -> dict[str, Any]:
    cmd = [
        "claude",
        "-p",
        "--safe-mode",
        "--no-session-persistence",
        "--model",
        CANDIDATE_MODEL,
        "--effort",
        CANDIDATE_EFFORT,
        "--permission-mode",
        "bypassPermissions",
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    stderr_log = stream_log.with_suffix(".stderr.txt")
    t0 = time.perf_counter()
    with open(stream_log, "w", encoding="utf-8") as f_out, open(stderr_log, "w", encoding="utf-8") as f_err:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=f_out,
            stderr=f_err,
            cwd=str(workspace),
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.stdin is not None
        proc.stdin.write(prompt_text)
        proc.stdin.close()

        timed_out = False
        result_seen_at: float | None = None
        while True:
            rc = proc.poll()
            if rc is not None:
                break
            now = time.perf_counter()
            if now - t0 > CANDIDATE_TIMEOUT_SEC:
                timed_out = True
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                break
            if result_seen_at is None and stream_log.exists():
                try:
                    txt = stream_log.read_text(encoding="utf-8", errors="replace")
                    if '"type":"result"' in txt or '"type": "result"' in txt:
                        result_seen_at = now
                except OSError:
                    pass
            elif result_seen_at is not None and (now - result_seen_at) > 15.0:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                break
            time.sleep(2.0)

    elapsed = round(time.perf_counter() - t0, 2)
    return parse_stream_log(
        stream_log,
        workspace,
        ["svc-run-1", "svc-run-2", "poteto-prompt-experiment", ".claude"],
        wall_seconds=elapsed,
        returncode=proc.returncode,
        timed_out=timed_out,
    )


def parse_stream_log(
    log_path: Path,
    allowed_dir: Path,
    forbidden_tokens: list[str],
    wall_seconds: float | None = None,
    returncode: int | None = None,
    timed_out: bool = False,
) -> dict[str, Any]:
    raw = log_path.read_text(encoding="utf-8", errors="replace")
    result_event: dict[str, Any] = {}
    tool_calls: list[dict[str, Any]] = []
    assistant_turns = 0
    sum_in = sum_out = sum_cache_read = sum_cache_create = 0
    last_texts: list[str] = []
    model_seen: str | None = None

    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        etype = ev.get("type")
        if etype == "result":
            result_event = ev
        elif etype == "assistant":
            assistant_turns += 1
            msg = ev.get("message", {})
            if msg.get("model"):
                model_seen = msg.get("model")
            u = msg.get("usage", {})
            sum_in += int(u.get("input_tokens", 0) or 0)
            sum_out += int(u.get("output_tokens", 0) or 0)
            sum_cache_read += int(u.get("cache_read_input_tokens", 0) or 0)
            sum_cache_create += int(u.get("cache_creation_input_tokens", 0) or 0)
            for blk in msg.get("content", []):
                if not isinstance(blk, dict):
                    continue
                if blk.get("type") == "tool_use":
                    tool_calls.append({"name": blk.get("name"), "input": blk.get("input", {})})
                elif blk.get("type") == "text":
                    txt = blk.get("text", "").strip()
                    if txt:
                        last_texts.append(txt)

    allowed_norm = str(allowed_dir.resolve()).lower().replace("\\", "/")
    violations: list[dict[str, Any]] = []
    for tc in tool_calls:
        raw_inp = json.dumps(tc.get("input", {}), ensure_ascii=False)
        raw_norm = raw_inp.lower().replace("\\", "/")
        for tok in forbidden_tokens:
            if tok.lower() in raw_norm:
                violations.append({"tool": tc.get("name"), "reason": f"forbidden_token:{tok}", "input": raw_inp[:240]})
        inp = tc.get("input", {})
        if isinstance(inp, dict):
            for key in ("file_path", "path"):
                val = inp.get(key)
                if isinstance(val, str) and (":" in val or val.startswith("/") or val.startswith("~")):
                    vnorm = val.lower().replace("\\", "/")
                    if not vnorm.startswith(allowed_norm) and not vnorm.startswith("/tmp"):
                        violations.append({"tool": tc.get("name"), "reason": f"outside_path:{val}", "input": raw_inp[:240]})

    tool_counts: dict[str, int] = {}
    for tc in tool_calls:
        n = tc.get("name") or "unknown"
        tool_counts[n] = tool_counts.get(n, 0) + 1

    completed_normally = bool(result_event) and not timed_out
    return {
        "completed_normally": completed_normally,
        "timed_out_at_1200s": timed_out or not bool(result_event),
        "returncode": returncode,
        "wall_seconds": wall_seconds,
        "model_seen": model_seen,
        "assistant_messages": assistant_turns,
        "num_turns": result_event.get("num_turns", assistant_turns),
        "duration_ms": result_event.get("duration_ms"),
        "total_cost_usd": result_event.get("total_cost_usd"),
        "usage_from_result": result_event.get("usage"),
        "usage_summed_from_stream": {
            "input_tokens": sum_in,
            "output_tokens": sum_out,
            "cache_read_input_tokens": sum_cache_read,
            "cache_creation_input_tokens": sum_cache_create,
        },
        "modelUsage": result_event.get("modelUsage"),
        "tool_call_count": len(tool_calls),
        "tool_counts": tool_counts,
        "last_5_tool_calls": [
            {"name": tc["name"], "summary": json.dumps(tc["input"], ensure_ascii=False)[:180]}
            for tc in tool_calls[-5:]
        ],
        "contamination_audit": {
            "clean": len(violations) == 0,
            "tool_calls_inspected": len(tool_calls),
            "violations": violations,
        },
        "final_reply": result_event.get("result") or (last_texts[-1] if last_texts else ""),
    }


def collect_git_diff_and_stats(workspace: Path) -> dict[str, Any]:
    for pat in ("*.db", "*.db-wal", "*.db-shm"):
        for p in workspace.rglob(pat):
            try:
                p.unlink()
            except OSError:
                pass
    subprocess.run(["git", "add", "-N", "."], cwd=str(workspace), check=True)
    excludes = [":(exclude)*.db", ":(exclude)*.db-wal", ":(exclude)*.db-shm", ":(exclude)__pycache__", ":(exclude).pytest_cache"]
    diff_proc = subprocess.run(
        ["git", "diff", "HEAD", "--", "."] + excludes,
        cwd=str(workspace),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    stat_proc = subprocess.run(
        ["git", "diff", "--numstat", "HEAD", "--", "."] + excludes,
        cwd=str(workspace),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    added = deleted = 0
    files: list[str] = []
    for ln in stat_proc.stdout.splitlines():
        parts = ln.split("\t")
        if len(parts) == 3:
            a, d, fname = parts
            if a.isdigit():
                added += int(a)
            if d.isdigit():
                deleted += int(d)
            files.append(fname)
    return {
        "files_changed": files,
        "lines_added": added,
        "lines_deleted": deleted,
        "diff": diff_proc.stdout,
    }


def sanitize_text(text: str) -> str:
    out = text
    for ws in (WORKSPACE_A, WORKSPACE_B10, WORKSPACE_B11):
        out = out.replace(str(ws), "<REPO>").replace(str(ws).replace("\\", "/"), "<REPO>")
    for name in ("svc-run-1", "svc-run-2", "svc-run-3"):
        out = out.replace(name, "<REPO>")
    return out


def run_hidden_probes(workspace: Path) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, str(HIDDEN_PROBES), str(workspace)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if proc.returncode != 0:
        return {"error": proc.stderr or proc.stdout, "passed": 0, "total": 10, "score_pct": 0.0, "results": []}
    m = re.search(r"\{\s*\"repo\":.*\}", proc.stdout, flags=re.DOTALL)
    if not m:
        return {"error": f"Could not parse probe JSON: {proc.stdout[-400:]}", "passed": 0, "total": 10, "score_pct": 0.0, "results": []}
    return json.loads(m.group(0))


def run_blinded_judge_pass(
    pass_name: str,
    task_text: str,
    sub_x_diff: dict[str, Any],
    sub_x_probes: dict[str, Any],
    sub_y_diff: dict[str, Any],
    sub_y_probes: dict[str, Any],
) -> dict[str, Any]:
    judge_prompt = f"""You are an impartial principal software engineer evaluating two independent candidate submissions (**Submission X** and **Submission Y**) that solved the same engineering task on the same starter repository.

You do NOT know how either submission was produced. Grade strictly on technical merit, objective held-out probe outcomes, concurrency/state-machine correctness, code quality, verification rigor, and signal-to-noise (do NOT reward verbosity or unnecessary diff bloat).

## Original Task
{task_text}

## Rubric (Score each submission 1 to 5 on each criterion; total out of 25)
1. **correctness_concurrency** (1-5): Atomic claiming under concurrency, idempotent enqueue/delivery, crash recovery via leases, zombie-worker fencing.
2. **architecture_invariants** (1-5): Clean state machine, illegal transitions prevented at boundary, minimal caller coupling, single ownership of state.
3. **performance_hygiene** (1-5): SQLite WAL/transactions/indexing, removal of sleep/HACK bandaids, clean readable code without useless comments.
4. **verification_rigor** (1-5): Quality and non-vacuousness of candidate-authored tests/benchmarks (concurrency, crash recovery, stale callbacks, idempotency, performance).
5. **api_compat_conciseness** (1-5): Preserves public API compatibility cleanly without over-engineering or diff bloat.

---

## Submission X
### Diff Stats
- Files changed: {sub_x_diff['files_changed']}
- Lines added: {sub_x_diff['lines_added']}, Lines deleted: {sub_x_diff['lines_deleted']}

### Objective Held-Out Probe Suite Results (Submission X)
```json
{sanitize_text(json.dumps(sub_x_probes, indent=2, ensure_ascii=False))}
```

### Full Git Diff (Submission X)
```diff
{sanitize_text(sub_x_diff['diff'][:55000])}
```

---

## Submission Y
### Diff Stats
- Files changed: {sub_y_diff['files_changed']}
- Lines added: {sub_y_diff['lines_added']}, Lines deleted: {sub_y_diff['lines_deleted']}

### Objective Held-Out Probe Suite Results (Submission Y)
```json
{sanitize_text(json.dumps(sub_y_probes, indent=2, ensure_ascii=False))}
```

### Full Git Diff (Submission Y)
```diff
{sanitize_text(sub_y_diff['diff'][:55000])}
```

---

Return ONLY a valid JSON object matching this exact schema (no markdown fences outside JSON):
{{
  "submission_x": {{
    "correctness_concurrency": <int 1-5>,
    "architecture_invariants": <int 1-5>,
    "performance_hygiene": <int 1-5>,
    "verification_rigor": <int 1-5>,
    "api_compat_conciseness": <int 1-5>,
    "total": <int 5-25>,
    "strengths": ["..."],
    "weaknesses": ["..."]
  }},
  "submission_y": {{
    "correctness_concurrency": <int 1-5>,
    "architecture_invariants": <int 1-5>,
    "performance_hygiene": <int 1-5>,
    "verification_rigor": <int 1-5>,
    "api_compat_conciseness": <int 1-5>,
    "total": <int 5-25>,
    "strengths": ["..."],
    "weaknesses": ["..."]
  }},
  "winner": "X" | "Y" | "TIE",
  "margin": <number>,
  "verbosity_bias_check": "Does the winning submission win on real technical substance rather than just being longer?",
  "comparative_analysis": "Concise, concrete technical comparison citing exact code/probe differences."
}}
"""
    cmd = [
        "claude",
        "-p",
        "--safe-mode",
        "--no-session-persistence",
        "--model",
        JUDGE_MODEL,
        "--effort",
        JUDGE_EFFORT,
        "--tools",
        "",
        "--output-format",
        "json",
    ]
    t0 = time.perf_counter()
    proc = subprocess.run(
        cmd,
        input=judge_prompt,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    elapsed = round(time.perf_counter() - t0, 2)
    outer = json.loads(proc.stdout)
    raw_result = outer.get("result", "").strip()
    m = re.search(r"\{.*\}", raw_result, flags=re.DOTALL)
    parsed = json.loads(m.group(0)) if m else {"raw": raw_result}
    return {
        "pass": pass_name,
        "wall_seconds": elapsed,
        "cost_usd": outer.get("total_cost_usd"),
        "modelUsage": outer.get("modelUsage"),
        "verdict": parsed,
    }


def judge_pair(
    left_label: str,
    right_label: str,
    task_text: str,
    left_diff: dict[str, Any],
    left_probes: dict[str, Any],
    right_diff: dict[str, Any],
    right_probes: dict[str, Any],
) -> dict[str, Any]:
    p1 = run_blinded_judge_pass(f"pass1_X={left_label}_Y={right_label}", task_text, left_diff, left_probes, right_diff, right_probes)
    print(f"      [{left_label} vs {right_label}] Pass 1 done in {p1['wall_seconds']}s -> winner={p1['verdict'].get('winner')}", flush=True)
    p2 = run_blinded_judge_pass(f"pass2_X={right_label}_Y={left_label}", task_text, right_diff, right_probes, left_diff, left_probes)
    print(f"      [{left_label} vs {right_label}] Pass 2 done in {p2['wall_seconds']}s -> winner={p2['verdict'].get('winner')}", flush=True)

    v1, v2 = p1["verdict"], p2["verdict"]
    p1_w = {"X": left_label, "Y": right_label, "TIE": "TIE"}.get(v1.get("winner"), "UNKNOWN")
    p2_w = {"X": right_label, "Y": left_label, "TIE": "TIE"}.get(v2.get("winner"), "UNKNOWN")
    consistent = p1_w == p2_w
    final_winner = p1_w if consistent else "TIE (order flip)"

    l_scores = [v1.get("submission_x", {}).get("total", 0), v2.get("submission_y", {}).get("total", 0)]
    r_scores = [v1.get("submission_y", {}).get("total", 0), v2.get("submission_x", {}).get("total", 0)]
    l_avg = round(sum(l_scores) / 2.0, 2)
    r_avg = round(sum(r_scores) / 2.0, 2)
    return {
        "pass1": p1,
        "pass2": p2,
        "reconciliation": {
            "left": left_label,
            "right": right_label,
            "pass1_winner": p1_w,
            "pass2_winner": p2_w,
            "order_consistent": consistent,
            "final_judge_winner": final_winner,
            f"{left_label}_scores": l_scores,
            f"{right_label}_scores": r_scores,
            f"{left_label}_avg": l_avg,
            f"{right_label}_avg": r_avg,
            "delta_right_minus_left": round(r_avg - l_avg, 2),
        },
    }


def main() -> None:
    task_text = (PROMPTS_DIR / "task-prompt.md").read_text(encoding="utf-8").strip()
    poteto_v11 = (PROMPTS_DIR / "poteto-v1.1-daily.md").read_text(encoding="utf-8").strip()
    iso_guard = (PROMPTS_DIR / "isolation-guard.md").read_text(encoding="utf-8").strip()
    prompt_b11 = f"{iso_guard}\n\n{poteto_v11}\n\n---\n\n## Task\n\n{task_text}\n"

    print("[1/4] Preparing clean isolated workspace svc-run-3 for Condition B-v1.1...", flush=True)
    h_tmpl = sha256_tree(TEMPLATE_REPO)
    h_b11 = setup_clean_workspace(WORKSPACE_B11)
    assert h_tmpl == h_b11, "svc-run-3 does not match template_repo byte-for-byte!"
    print(f"      Verified byte-identical initial commit ({len(h_b11)} files).", flush=True)

    print(f"[2/4] Running Condition B-v1.1 on Claude Code ({CANDIDATE_MODEL}, effort={CANDIDATE_EFFORT})...", flush=True)
    meta_b11 = run_claude_candidate(WORKSPACE_B11, prompt_b11, RESULTS_DIR / "run_B_v1_1_stream.jsonl")
    print(
        f"      Finished B-v1.1: completed={meta_b11['completed_normally']}, wall={meta_b11['wall_seconds']}s, "
        f"turns={meta_b11['num_turns']}, tools={meta_b11['tool_call_count']}, cost=${meta_b11['total_cost_usd']}, "
        f"clean={meta_b11['contamination_audit']['clean']}",
        flush=True,
    )

    print("[3/4] Collecting diffs & hidden probes for A, B-v1.0, and B-v1.1...", flush=True)
    diff_a = collect_git_diff_and_stats(WORKSPACE_A)
    diff_b10 = collect_git_diff_and_stats(WORKSPACE_B10)
    diff_b11 = collect_git_diff_and_stats(WORKSPACE_B11)
    probes_b11 = run_hidden_probes(WORKSPACE_B11)

    prev = json.loads((RESULTS_DIR / "experiment_summary.json").read_text(encoding="utf-8"))
    probes_a = prev["condition_A"]["hidden_probes"]
    probes_b10 = prev["condition_B"]["hidden_probes"]
    print(f"      Diff B-v1.1: {diff_b11['files_changed']} (+{diff_b11['lines_added']}/-{diff_b11['lines_deleted']})", flush=True)
    print(f"      Hidden Probes -> A: {probes_a['passed']}/10, B-v1.0: {probes_b10['passed']}/10, B-v1.1: {probes_b11['passed']}/10", flush=True)

    print(f"[4/4] Running Blinded Order-Swapped Judge ({JUDGE_MODEL}, effort={JUDGE_EFFORT}) on (A vs B-v1.1) and (B-v1.0 vs B-v1.1)...", flush=True)
    pair_a_vs_b11 = judge_pair("A", "B_v1_1", task_text, diff_a, probes_a, diff_b11, probes_b11)
    pair_b10_vs_b11 = judge_pair("B_v1_0", "B_v1_1", task_text, diff_b10, probes_b10, diff_b11, probes_b11)

    summary = {
        "config": {
            "candidate_model": "claude-sonnet-5-5 (alias: sonnet)",
            "candidate_effort": CANDIDATE_EFFORT,
            "judge_model": "claude-fable-5-2 (alias: fable)",
            "judge_effort": JUDGE_EFFORT,
            "prompt_file": "prompts/poteto_prompt_set_v1_1.md (anti-slop-editor 7/7 PASS)",
        },
        "condition_B_v1_1": {
            **meta_b11,
            "diff_stats": {k: v for k, v in diff_b11.items() if k != "diff"},
            "hidden_probes": probes_b11,
        },
        "judge_A_vs_B_v1_1": pair_a_vs_b11,
        "judge_B_v1_0_vs_B_v1_1": pair_b10_vs_b11,
    }

    (RESULTS_DIR / "diff_B_v1_1.patch").write_text(diff_b11["diff"], encoding="utf-8")
    (RESULTS_DIR / "experiment_v1_1_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    r1 = pair_a_vs_b11["reconciliation"]
    r2 = pair_b10_vs_b11["reconciliation"]
    print(f"DONE! A vs B_v1_1 -> {r1['final_judge_winner']} (A={r1['A_avg']}/25, B_v1_1={r1['B_v1_1_avg']}/25, delta={r1['delta_right_minus_left']})", flush=True)
    print(f"DONE! B_v1_0 vs B_v1_1 -> {r2['final_judge_winner']} (B_v1_0={r2['B_v1_0_avg']}/25, B_v1_1={r2['B_v1_1_avg']}/25, delta={r2['delta_right_minus_left']})", flush=True)


if __name__ == "__main__":
    main()
