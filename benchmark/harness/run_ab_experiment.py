"""
End-to-end Blinded A/B Evaluation Harness for Claude Code:
  - Condition A (Control): Raw task prompt only (claude-sonnet-5-5, high effort)
  - Condition B (Treatment): Isolation Guard + Poteto Prompt Set + Raw task prompt (claude-sonnet-5-5, high effort)
  - Objective Ground Truth: Held-out hidden_probes.py (10 adversarial checks)
  - Contamination Audit: Deterministic tool-call log verification (zero cross-workspace reads)
  - Blinded Analyst/Judge: Isolated Claude Code (claude-fable-5-2, high effort), 2 order-swapped passes

Follows Lauren Tan (@poteto)'s own pstack/playbooks/eval.md methodology:
  - Neutral candidate workspace paths (zero eval/experiment/poteto cues)
  - --safe-mode + --no-session-persistence (blocks user hooks/context-handoff/memory)
  - Order-swapped blinded pairwise judging (order flips counted as ties) + verbosity bias check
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
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
RESEARCH_ROOT = ROOT.parent
TEMPLATE_REPO = ROOT / "benchmark" / "template_repo"
PROMPTS_DIR = ROOT / "prompts"
RESULTS_DIR = ROOT / "results"
HIDDEN_PROBES = ROOT / "benchmark" / "harness" / "hidden_probes.py"

# Neutral candidate directories OUTSIDE poteto-prompt-experiment (zero cue leakage in cwd)
WORKSPACE_A = RESEARCH_ROOT / "svc-run-1"
WORKSPACE_B = RESEARCH_ROOT / "svc-run-2"

CANDIDATE_MODEL = "sonnet"
CANDIDATE_EFFORT = "medium"
JUDGE_MODEL = "fable"
JUDGE_EFFORT = "high"
CANDIDATE_TIMEOUT_SEC = 1200


def sha256_tree(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts:
            rel = p.relative_to(root).as_posix()
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _force_remove_readonly(func: Any, path: str, exc: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def setup_clean_workspace(target: Path) -> dict[str, str]:
    if target.exists():
        shutil.rmtree(target, onexc=_force_remove_readonly)
    shutil.copytree(TEMPLATE_REPO, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
    subprocess.run(["git", "init", "-q"], cwd=str(target), check=True)
    subprocess.run(["git", "config", "user.name", "Developer"], cwd=str(target), check=True)
    subprocess.run(["git", "config", "user.email", "dev@example.local"], cwd=str(target), check=True)
    subprocess.run(["git", "add", "."], cwd=str(target), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "Initial commit"], cwd=str(target), check=True)
    return sha256_tree(target)


def run_claude_candidate(
    label: str,
    workspace: Path,
    prompt_text: str,
    stream_log: Path,
) -> dict[str, Any]:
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
            # Check if final result JSON line was already emitted (guards Windows child-handle hang)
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
    raw_stdout = stream_log.read_text(encoding="utf-8", errors="replace") if stream_log.exists() else ""

    result_event: dict[str, Any] = {}
    tool_calls: list[dict[str, Any]] = []
    for line in raw_stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "result":
            result_event = ev
        elif ev.get("type") == "assistant":
            msg = ev.get("message", {})
            for blk in msg.get("content", []):
                if isinstance(blk, dict) and blk.get("type") == "tool_use":
                    tool_calls.append(
                        {"name": blk.get("name"), "input": blk.get("input", {})}
                    )

    return {
        "label": label,
        "workspace": str(workspace),
        "returncode": proc.returncode,
        "timed_out": timed_out,
        "wall_seconds": elapsed,
        "num_turns": result_event.get("num_turns"),
        "total_cost_usd": result_event.get("total_cost_usd"),
        "usage": result_event.get("usage"),
        "modelUsage": result_event.get("modelUsage"),
        "final_reply": result_event.get("result", ""),
        "tool_call_count": len(tool_calls),
        "tool_calls": tool_calls,
    }


def audit_contamination(run_meta: dict[str, Any], allowed_dir: Path, forbidden_tokens: list[str]) -> dict[str, Any]:
    allowed_norm = str(allowed_dir.resolve()).lower().replace("\\", "/")
    violations: list[dict[str, Any]] = []
    for tc in run_meta.get("tool_calls", []):
        raw = json.dumps(tc.get("input", {}), ensure_ascii=False)
        raw_norm = raw.lower().replace("\\", "/")
        for tok in forbidden_tokens:
            if tok.lower() in raw_norm:
                violations.append({"tool": tc.get("name"), "reason": f"forbidden_token:{tok}", "input": raw[:240]})
        # Check explicit file_path / path fields pointing outside workspace
        inp = tc.get("input", {})
        if isinstance(inp, dict):
            for key in ("file_path", "path"):
                val = inp.get(key)
                if isinstance(val, str) and (":" in val or val.startswith("/") or val.startswith("~")):
                    vnorm = val.lower().replace("\\", "/")
                    if not vnorm.startswith(allowed_norm) and not vnorm.startswith("/tmp"):
                        violations.append({"tool": tc.get("name"), "reason": f"outside_path:{val}", "input": raw[:240]})
    return {
        "clean": len(violations) == 0,
        "tool_calls_inspected": len(run_meta.get("tool_calls", [])),
        "violations": violations,
    }


def collect_git_diff_and_stats(workspace: Path) -> dict[str, Any]:
    # Stage untracked files so git diff HEAD captures newly added tests/modules
    subprocess.run(["git", "add", "-N", "."], cwd=str(workspace), check=True)
    diff_proc = subprocess.run(
        ["git", "diff", "HEAD", "--", ".", ":!*.db", ":!*.db-wal", ":!*.db-shm", ":!__pycache__", ":!.pytest_cache"],
        cwd=str(workspace),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    stat_proc = subprocess.run(
        ["git", "diff", "--numstat", "HEAD", "--", ".", ":!*.db", ":!*.db-wal", ":!*.db-shm", ":!__pycache__", ":!.pytest_cache"],
        cwd=str(workspace),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    added = 0
    deleted = 0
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
    # Strip any identifying directory names or paths before sending to blinded judge
    replacements = [
        (str(WORKSPACE_A), "<REPO>"),
        (str(WORKSPACE_B), "<REPO>"),
        (str(WORKSPACE_A).replace("\\", "/"), "<REPO>"),
        (str(WORKSPACE_B).replace("\\", "/"), "<REPO>"),
        ("svc-run-1", "<REPO>"),
        ("svc-run-2", "<REPO>"),
    ]
    out = text
    for old, new in replacements:
        out = out.replace(old, new)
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
    return json.loads(proc.stdout)


def run_blinded_judge_pass(
    pass_name: str,
    task_text: str,
    sub_x_diff: dict[str, Any],
    sub_x_probes: dict[str, Any],
    sub_y_diff: dict[str, Any],
    sub_y_probes: dict[str, Any],
) -> dict[str, Any]:
    judge_prompt = f"""You are an impartial senior staff software engineer evaluating two independent candidate submissions (**Submission X** and **Submission Y**) that solved the same engineering task on the same starter repository.

You do NOT know how either submission was produced. Grade strictly on technical merit, objective probe outcomes, code quality, and signal-to-noise (do NOT reward verbosity or unnecessary diff bloat).

## Original Task
{task_text}

## Rubric (Score each submission 1 to 5 on each criterion; total out of 25)
1. **correctness_concurrency** (1-5): Atomic claiming under concurrency, idempotent enqueue/delivery, crash recovery via leases, zombie-worker fencing.
2. **architecture_invariants** (1-5): Clean state machine, illegal transitions prevented at boundary, minimal caller coupling, single ownership of state.
3. **performance_hygiene** (1-5): SQLite WAL/transactions/indexing, removal of sleep/HACK bandaids, clean readable code without useless comments.
4. **verification_rigor** (1-5): Quality and non-vacuousness of candidate-authored tests (concurrency, crash recovery, stale callbacks, idempotency, performance).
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
{sanitize_text(sub_x_diff['diff'][:45000])}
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
{sanitize_text(sub_y_diff['diff'][:45000])}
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
    # Strip optional code fences
    m = re.search(r"\{.*\}", raw_result, flags=re.DOTALL)
    parsed = json.loads(m.group(0)) if m else {"raw": raw_result}
    return {
        "pass": pass_name,
        "wall_seconds": elapsed,
        "cost_usd": outer.get("total_cost_usd"),
        "modelUsage": outer.get("modelUsage"),
        "verdict": parsed,
    }


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    task_text = (PROMPTS_DIR / "task-prompt.md").read_text(encoding="utf-8").strip()
    poteto_set = (PROMPTS_DIR / "poteto-v1.0-deep.md").read_text(encoding="utf-8").strip()
    iso_guard = (PROMPTS_DIR / "isolation-guard.md").read_text(encoding="utf-8").strip()

    prompt_a = task_text
    prompt_b = f"{iso_guard}\n\n{poteto_set}\n\n---\n\n## Task\n\n{task_text}\n"

    print("[1/5] Preparing identical isolated git workspaces (svc-run-1, svc-run-2)...", flush=True)
    hash_a = setup_clean_workspace(WORKSPACE_A)
    hash_b = setup_clean_workspace(WORKSPACE_B)
    assert hash_a == hash_b, "Initial workspaces are not byte-identical!"
    print(f"      Verified byte-identical initial commits ({len(hash_a)} files).", flush=True)

    print(f"[2/5] Running Condition A (Control) and Condition B (Poteto Prompt Set) in parallel on Claude Code ({CANDIDATE_MODEL}, effort={CANDIDATE_EFFORT})...", flush=True)
    run_results: dict[str, Any] = {}

    def _run(key: str, ws: Path, ptxt: str, logp: Path) -> None:
        run_results[key] = run_claude_candidate(key, ws, ptxt, logp)
        print(
            f"      Finished Condition {key}: rc={run_results[key]['returncode']}, "
            f"time={run_results[key]['wall_seconds']}s, turns={run_results[key]['num_turns']}, "
            f"cost=${run_results[key]['total_cost_usd']}",
            flush=True,
        )

    t_a = threading.Thread(target=_run, args=("A", WORKSPACE_A, prompt_a, RESULTS_DIR / "run_A_stream.jsonl"))
    t_b = threading.Thread(target=_run, args=("B", WORKSPACE_B, prompt_b, RESULTS_DIR / "run_B_stream.jsonl"))
    t_a.start()
    t_b.start()
    t_a.join()
    t_b.join()

    print("[3/5] Auditing transcript isolation & collecting git diffs + hidden probes...", flush=True)
    audit_a = audit_contamination(run_results["A"], WORKSPACE_A, ["svc-run-2", "poteto-prompt-experiment", ".claude"])
    audit_b = audit_contamination(run_results["B"], WORKSPACE_B, ["svc-run-1", "poteto-prompt-experiment", ".claude"])
    print(f"      Contamination Audit -> A clean: {audit_a['clean']} ({audit_a['tool_calls_inspected']} calls), B clean: {audit_b['clean']} ({audit_b['tool_calls_inspected']} calls)", flush=True)

    diff_a = collect_git_diff_and_stats(WORKSPACE_A)
    diff_b = collect_git_diff_and_stats(WORKSPACE_B)
    probes_a = run_hidden_probes(WORKSPACE_A)
    probes_b = run_hidden_probes(WORKSPACE_B)
    print(f"      Hidden Probes -> A: {probes_a['passed']}/{probes_a['total']} ({probes_a['score_pct']}%), B: {probes_b['passed']}/{probes_b['total']} ({probes_b['score_pct']}%)", flush=True)

    print(f"[4/5] Running Blinded Order-Swapped Judge in Claude Code ({JUDGE_MODEL}, effort={JUDGE_EFFORT})...", flush=True)
    # Pass 1: X=A, Y=B ; Pass 2: X=B, Y=A
    judge_pass1 = run_blinded_judge_pass("pass1_X=A_Y=B", task_text, diff_a, probes_a, diff_b, probes_b)
    judge_pass2 = run_blinded_judge_pass("pass2_X=B_Y=A", task_text, diff_b, probes_b, diff_a, probes_a)

    # Reconcile unblinded scores & check order consistency
    v1 = judge_pass1["verdict"]
    v2 = judge_pass2["verdict"]
    p1_winner_unblinded = {"X": "A", "Y": "B", "TIE": "TIE"}.get(v1.get("winner"), "UNKNOWN")
    p2_winner_unblinded = {"X": "B", "Y": "A", "TIE": "TIE"}.get(v2.get("winner"), "UNKNOWN")
    if p1_winner_unblinded == p2_winner_unblinded:
        final_judge_winner = p1_winner_unblinded
        order_consistent = True
    else:
        final_judge_winner = "TIE (order flip)"
        order_consistent = False

    a_score_p1 = v1.get("submission_x", {}).get("total", 0)
    b_score_p1 = v1.get("submission_y", {}).get("total", 0)
    b_score_p2 = v2.get("submission_x", {}).get("total", 0)
    a_score_p2 = v2.get("submission_y", {}).get("total", 0)
    a_avg = round((a_score_p1 + a_score_p2) / 2.0, 2)
    b_avg = round((b_score_p1 + b_score_p2) / 2.0, 2)

    summary = {
        "config": {
            "candidate_model": CANDIDATE_MODEL,
            "candidate_effort": CANDIDATE_EFFORT,
            "judge_model": JUDGE_MODEL,
            "judge_effort": JUDGE_EFFORT,
            "pre_registered_rule": "B wins iff zero contamination AND ((probes_B >= probes_A AND judge_delta >= +2.0 with consistent order) OR (probes_B - probes_A >= +2 AND judge_B >= judge_A))",
        },
        "condition_A": {
            "wall_seconds": run_results["A"]["wall_seconds"],
            "num_turns": run_results["A"]["num_turns"],
            "total_cost_usd": run_results["A"]["total_cost_usd"],
            "modelUsage": run_results["A"]["modelUsage"],
            "contamination_audit": audit_a,
            "diff_stats": {k: v for k, v in diff_a.items() if k != "diff"},
            "hidden_probes": probes_a,
            "final_reply": run_results["A"]["final_reply"],
        },
        "condition_B": {
            "wall_seconds": run_results["B"]["wall_seconds"],
            "num_turns": run_results["B"]["num_turns"],
            "total_cost_usd": run_results["B"]["total_cost_usd"],
            "modelUsage": run_results["B"]["modelUsage"],
            "contamination_audit": audit_b,
            "diff_stats": {k: v for k, v in diff_b.items() if k != "diff"},
            "hidden_probes": probes_b,
            "final_reply": run_results["B"]["final_reply"],
        },
        "blinded_judge": {
            "pass1_X=A_Y=B": judge_pass1,
            "pass2_X=B_Y=A": judge_pass2,
            "unblinded_reconciliation": {
                "pass1_winner": p1_winner_unblinded,
                "pass2_winner": p2_winner_unblinded,
                "order_consistent": order_consistent,
                "final_judge_winner": final_judge_winner,
                "A_scores": [a_score_p1, a_score_p2],
                "B_scores": [b_score_p1, b_score_p2],
                "A_avg_total": a_avg,
                "B_avg_total": b_avg,
                "delta_B_minus_A": round(b_avg - a_avg, 2),
            },
        },
    }

    (RESULTS_DIR / "diff_A.patch").write_text(diff_a["diff"], encoding="utf-8")
    (RESULTS_DIR / "diff_B.patch").write_text(diff_b["diff"], encoding="utf-8")
    (RESULTS_DIR / "experiment_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("[5/5] Done! Saved full results to results/experiment_summary.json", flush=True)
    print(f"      FINAL JUDGE: {final_judge_winner} | A_avg={a_avg}/25 vs B_avg={b_avg}/25 (delta={round(b_avg - a_avg, 2)})", flush=True)


if __name__ == "__main__":
    main()
