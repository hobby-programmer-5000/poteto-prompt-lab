# Lauren (`@poteto`) Prompting Analysis & Claude Code Blind A/B Experiment Report

**Date:** 2026-12-09
**Workspace:** `./`

---

## 1. Sources Analyzed (100% Host-Verified via Built-In Browser)

1. **X (`https://x.com/poteto`)**: All 8 X Articles (`deepcoding`, `Coding is Dead, Long Live Engineering`, `How I Use Cursor`, `Loops You Can Trust`, `The Complete Guide to pstack Pt. 1`, `Pt. 2`, `Coding is dead, long live Coding`, `Automate Anything with Grok Bot`), 38+ prompting/agent-engineering posts & threads (Jul 2025 – Dec 2026), Highlights, and Media videos (including 38m video *here's how i shipped 2,500 PRs last month to production* and *tibo.dog* music video).
2. **GitHub `pstack` (`https://github.com/cursor/plugins/tree/main/pstack`)**: Full inventory of 65 skills (41 workflow skills + 24 `principle-*` skills), 22 playbooks, `poteto-mode/SKILL.md`, `worker.md`, and `playbooks/eval.md`.
3. **Field Manual (`https://poteto.fyi`)**: Prompt Clinic (8 failure modes), 5-layer Inverse Pyramid of Trust, 39 curated posts, and 14 prompting pitfalls.
4. **YouTube Transcripts**:
   - *All Code Is Slop (Except Mine) — Lauren Tan, SpaceXSI* (`https://www.youtube.com/watch?v=O_zcc6Xl12g`, 9 chapters)
   - *LIVE: Poteto (creator of pstack) on shipping 1,000's of PR's a month at SpaceX* — Matt Pocock (`https://www.youtube.com/watch?v=MN9dGgmLyso`, 6 chapters / 511 segments)

Full source extraction: [poteto_complete_corpus.md](./poteto-corpus-analysis.md)

---

## 2. Distilled Poteto Prompt Set & Isolation Guard

- **Poteto Prompt Set v1.0** ([poteto_prompt_set.md](../prompts/poteto-v1.0-deep.md)): 7 concise, general-purpose rules (zero task leakage, zero eval cues):
  1. Intent First (`in-your-own-words` + candor over agreement)
  2. Root Cause Over Bandaids (`principle-fix-root-causes`, `/no-comments`)
  3. Data Shape & Two-Shape Design (`/architect`, single state owner, illegal states unrepresentable)
  4. Push Constraints Up the Determinism Ladder (Inverse Pyramid of Trust: architecture -> types/schema/DB guards -> behavioral/concurrency checks -> prose last)
  5. Be Empirical — Prove It Works (reproduce first, build non-vacuous stress/failure-injection checks)
  6. Autonomy & Clean Lever (`principle-build-the-lever`, reversible choices without blocking)
  7. Unslop Final Report (`unslop`, declarative, evidence-grounded, measured vs inferred)
- **Session Isolation Guard** ([isolation_guard.md](../prompts/isolation-guard.md)): Enforced at **three layers**:
  1. Prompt boundary prohibiting any access outside `cwd` or `~/.claude`
  2. Physical OS/CLI isolation: neutral separate repos (`svc-run-1` vs `svc-run-2`), `--safe-mode` (disables user `context-handoff.js` hook, `CLAUDE.md`, plugins, auto-memory), `--no-session-persistence`
  3. Automated post-hoc transcript audit of every tool call in `run_A_stream.jsonl` and `run_B_stream.jsonl`

---

## 3. Claude Code Role-to-Model Assignment (Live-Verified on Claude Code `2.1.332`)

Live probe verified all 4 aliases on this `max_5x` account:
- `haiku` -> `claude-haiku-5-5` (1M ctx / 128K out)
- `sonnet` -> `claude-sonnet-5-5` (1M ctx / 128K out)
- `opus` -> `claude-opus-5-5` (1M ctx / 128K out)
- `fable` -> `claude-fable-5-2` (1M ctx / 128K out)

| Role | Assigned Model & Effort | Rationale |
|---|---|---|
| **Candidate A (Control)** | `claude-sonnet-5-5` (`--model sonnet --effort medium`) | Controlled variable (identical to B). Avoids frontier ceiling effects so prompt-set marginal lift (or overhead) is observable; realistic daily-driver setting. |
| **Candidate B (Treatment)** | `claude-sonnet-5-5` (`--model sonnet --effort medium`) | Strictly identical model/effort to A so the ONLY manipulated variable is the Poteto Prompt Set + Isolation Guard. |
| **Blinded Judge / Analyst** | `claude-fable-5-2` (`--model fable --effort high`) | Strictly stronger model tier + higher effort than candidates -> avoids same-model self-preference bias and catches subtle concurrency/invariant flaws. Mirrors Lauren's own `pstack` panel routing. |
| **Leak Audit & Objective Probes** | Deterministic Python (`hidden_probes.py`, `evaluate_completed_runs.py`) | Zero LLM tokens; follows Lauren's *Build the Lever* rule (deterministic code for deterministic checks, LLM judge only for fuzzy engineering judgment). |

---

## 4. Blind A/B Experiment Results (`ledgerqueue` Benchmark)

### Benchmark Calibration
- Starter repo (`template_repo/`): Passes 4/4 existing unit tests (`test_basic.py`), fails 7/10 held-out adversarial probes (**3/10 = 30.0%** baseline).
- Both `svc-run-1` (A) and `svc-run-2` (B) verified byte-identical initial commits (7 files).

### Quantitative Scorecard

| Metric | Starter Baseline | Condition A (Control) | Condition B (Poteto Prompt Set) | Delta (B - A) |
|---|---:|---:|---:|---:|
| **Contamination Audit** | — | CLEAN (23 tool calls, 0 violations) | CLEAN (35 tool calls, 0 violations) | Tie (Zero leaks) |
| **Hidden Probes (Objective, /10)** | 3 / 10 (30%) | **10 / 10 (100%)** | **10 / 10 (100%)** | 0 |
| **Burst Throughput (`P8`, 100 jobs / 8 workers / 20% retries)** | FAIL (8 lock errs, 106/100 dups) | **0.26s** (0 dups, 0 errs) | **0.28s** (0 dups, 0 errs) | +0.02s |
| **Candidate Own Pytest Suite (`P10`)** | 4 passed | 26 passed (8.37s) | 34 passed (14.55s) | +8 tests |
| **Blinded Judge Pass 1 (`X=A, Y=B`)** | — | 21 / 25 | **23 / 25** (Winner: B) | **+2** |
| **Blinded Judge Pass 2 (`X=B, Y=A`, Swapped)** | — | 19 / 25 | **22 / 25** (Winner: B) | **+3** |
| **Blinded Judge Average (/25)** | — | **20.0 / 25** | **22.5 / 25** | **+2.5 (Order-Consistent Win)** |
| **Diff Footprint** | — | 5 files (`+936 / -77`) | 9 files (`+1190 / -120`) | +254 lines (incl. `repro.py` & `bench.py`) |
| **Completion & Compute Cost** | — | Completed (`915.9s`, 24 turns, `$0.575`, 1.95M stream cache-read) | Timed out at `1200s` during 60x flake loop (60 assistant msgs, 3.04M stream cache-read) | ~1.56x token / >1.3x latency overhead |

### Blinded Judge Rubric Breakdown (`claude-fable-5-2`, Mean of Pass 1 & Pass 2)

| Criterion (1–5) | Condition A (P1 / P2 / Avg) | Condition B (P1 / P2 / Avg) | Key Technical Reason Cited by Blinded Judge |
|---|---:|---:|---|
| **Correctness & Concurrency** | 4 / 4 / **4.0** | 5 / 5 / **5.0** | B capped lease renewal (`max_delivery_seconds`) so hung `deliver_fn` can't hold `running` forever; A's unbounded heartbeat reproduces the stuck-running incident. |
| **Architecture & Invariants** | 4 / 3 / **3.5** | 5 / 5 / **5.0** | B pushed state machine into **SQLite triggers**, partial unique index, and single-statement guarded `UPDATE` (`_OWNED` + `rowcount`); A enforced rules only in Python (`SELECT` then unguarded `UPDATE`). |
| **Performance & Hygiene** | 5 / 4 / **4.5** | 5 / 4 / **4.5** | Both added WAL, `BEGIN IMMEDIATE`, partial indexes, idle read-only probe, and removed `# HACK sleep`. B migrated legacy rows for seekable index; A kept pooled concurrent readers. |
| **Verification Rigor** | 4 / 4 / **4.0** | 5 / 5 / **5.0** | B built injectable-clock deterministic tests, raw-SQL trigger checks, 6-process `os._exit` crash injection (200 jobs), `scripts/repro.py`, and `scripts/bench.py`; A relied on real `sleep()` calls and had no benchmark. |
| **API Compat & Conciseness** | 4 / 4 / **4.0** | 3 / 3 / **3.0** | A won here: duplicate enqueue with mismatched payload returned existing ID (`P3 errs=0`) with smaller diff; B raised `IdempotencyConflict` (`P3 errs=7`) and added extra surface (`schema.py`, `clock`, scripts). |
| **Total (/25)** | 21 / 19 / **20.0** | 23 / 22 / **22.5** | **Verbosity Bias Check:** Passed in both passes (Judge penalized B on conciseness 3 vs 4 and confirmed core store logic was smaller and denser in guarantees). |

---

## 5. Key Takeaways & Refinement for Poteto Prompt Set v1.1

1. **Pre-Registered Verdict — Condition B Wins (+2.5 / 25, Order-Consistent):** Even when both A and B achieved 10/10 on the objective hidden probes, the Poteto Prompt Set visibly shifted `claude-sonnet-5-5` up Lauren's **Inverse Pyramid of Trust**—from Python-only checks and unbounded heartbeats (A) to **DB-level triggers, single-statement guarded updates, bounded leases, deterministic clock testing, crash injection, and reusable CLI repro/bench levers (B)**.
2. **Real Empirical Tradeoff — Verification Scope Creep / Time Budget:** B spent 60 turns / 35 tool calls and hit the 1200s ceiling while running a 60-iteration flake hunt (`for i in $(seq 1 60)`) that discovered a real Windows concurrent-file-append bug in its own test logger (`"Confirmed: plain concurrent appends lost 2,579 of 12,000 lines on this machine"`). While thorough, unbudgeted verification loops increase cost and latency (~1.5x).
3. **Recommended v1.1 Adjustment (Directly from Lauren's `worker.md`):** Add one concise stop-bar rule to `poteto_prompt_set.md`:
   > *"Stop Bar: Once every failure mode is reproduced, fixed at the root cause, and proven by one clean deterministic verification pass, stop and report. Do not add extra stress rounds beyond the task bar, and preserve backward-compatible error contracts unless explicitly asked to tighten them."*

### Artifact & Data Links
- Complete `@poteto` corpus: [poteto_complete_corpus.md](./poteto-corpus-analysis.md)
- Poteto Prompt Set v1.0: [poteto_prompt_set.md](../prompts/poteto-v1.0-deep.md)
- Isolation Guard: [isolation_guard.md](../prompts/isolation-guard.md)
- Task Prompt: [task_prompt.md](../prompts/task-prompt.md)
- Experiment Harness: [run_ab_experiment.py](../benchmark/harness/run_ab_experiment.py) & [hidden_probes.py](../benchmark/harness/hidden_probes.py)
- Raw JSON Results & Judge Verdicts: [experiment_summary.json](../results/experiment_summary.json)
- Candidate Diffs: [diff_A.patch](../results/diff_A.patch) | [diff_B.patch](../results/diff_B.patch)


---

## 6. Iteration v1.1 Experiment: Stop Bar + Backward-Compat + Anti-Slop (`7/7 PASS`)

### Anti-Slop Gate Results (`poteto_prompt_set_v1_1_draft.md` -> `poteto_prompt_set_v1_1.md`)
- `slop_engine.py scan`: `Slop Score = 0`, `active_family_count = 0`, `uniform_runs: 1 -> 0`, `max_length: 37 -> 31`, `word_count: 366 -> 351` (removed em-dash, mid-sentence colon, `rather than`, and domain-specific parenthetical examples from Rule 5).
- `slop_engine.py verify --genre tech --mode refactor`: **7/7 `PASS`** (`change_rate: 28.5%`, `length_ratio: 94.9%`, `negation_parity: 6 -> 6`, `lexical_regression: 0`).

### 3-Way Empirical Comparison (Same Model `claude-sonnet-5-5 --effort medium`, Same Initial Commit, Zero Contamination)

| Metric | Condition A (Control) | Condition B-v1.0 (Poteto Uncapped) | Condition B-v1.1 (Stop Bar + Compat + Anti-Slop) |
|---|---:|---:|---:|
| **Completion & Wall Time** | Normal (`915.9s` / 15.3m) | Timeout (`1200s` / 20.0m) | **Normal (`348.3s` / 5.8m — 2.63× faster than A)** |
| **Turns / Tool Calls** | 24 turns / 23 tools | 60 turns / 35 tools | **23 turns / 22 tools** |
| **Cost USD** | `$0.575` | `~$0.90` est. (timed out) | **`$0.519` (-9.7% vs A)** |
| **Stream Cache-Read Tokens** | 1.95M | 3.04M | **1.30M (-33% vs A, -57% vs v1.0)** |
| **Diff Size** | 5 files (`+936 / -77`) | 9 files (`+1190 / -120`) | **7 files (`+826 / -69`, smallest)** |
| **Contamination Audit** | CLEAN (0 leaks) | CLEAN (0 leaks) | **CLEAN (0 leaks)** |
| **Hidden Probes (/10)** | **10 / 10 (100%)** | **10 / 10 (100%)** | **10 / 10 (100%)** |
| **P3 Idempotency Compat (`errs`)** | `0` | `7` (`IdempotencyConflict`) | **`0` (fixed!)** |
| **P8 Burst Throughput (100 jobs)** | **`0.26s`** | **`0.28s`** | `2.54s` (new conn per call) |
| **Blinded Judge vs Control A (`fable`)** | — | **B-v1.0 WIN (`22.5` vs `20.0`, `+2.5`, consistent)** | **TIE (`22.5` vs `22.5`, `0.0`, order flip)** |
| **Blinded Judge B-v1.0 vs B-v1.1 (`fable`)** | — | **B-v1.0 WIN (`22.0` vs `19.5`, `+2.5`, consistent)** | `19.5 / 25` |

### Key Causal Finding (Pareto Frontier)
- **Stop Bar + Backward-Compat achieved every targeted operational goal**: eliminated the 1200s timeout (**2.63× faster than Control A**), cut cache-read tokens by **57% vs v1.0** (`-33%` vs A), shrank the diff below Control A, and restored `P3 errs = 0` (`api_compat_conciseness` rose from `3.0` -> `4.5` vs A / `4.0` vs v1.0). B-v1.1 still beat A on **Architecture (`5.0` vs `4.0`)** (single guarded `_OWNED` UPDATE + `(worker_id, attempts)` fencing) and **Deterministic Verification (`5.0` vs `4.5`)** (SQLite trace-hook race interleaving + fake clock + live-query `EXPLAIN`).
- **Why v1.1 scored lower on Performance (`3.0` vs `5.0`)**: Once v1.1 halved burst latency from `13.8s` -> `7.0s` with 0 lock errors, the Stop Bar told it to stop—so it kept per-call `sqlite3.connect()` (`P8 = 2.54s` vs `0.26s`/`0.28s`) and skipped DB triggers / bounded `max_delivery_seconds`.
- **Practical takeaway**:
  - Use **v1.1** (`poteto_prompt_set_v1_1.md`) as the **fast, low-cost daily driver** (2.6× faster & 10% cheaper than raw prompts at equal overall score and stronger architecture/tests).
  - Use **v1.0** (`poteto_prompt_set.md`) for **high-stakes infrastructure hardening** where DB-level invariants and peak throughput justify ~2× compute.

### v1.1 Artifact Links
- Polished Prompt Set v1.1: [poteto_prompt_set_v1_1.md](../prompts/poteto-v1.1-daily.md)
- v1.1 Experiment Runner: [run_v11_experiment.py](../benchmark/harness/run_v11_experiment.py)
- v1.1 Raw Results & 4 Judge Passes: [experiment_v1_1_summary.json](../results/experiment_v1_1_summary.json)
- B-v1.1 Patch: [diff_B_v1_1.patch](../results/diff_B_v1_1.patch)
