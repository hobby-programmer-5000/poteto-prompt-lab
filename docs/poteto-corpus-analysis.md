# Lauren Tan (`@poteto`) Complete Prompting & Agent Engineering Analysis

> **Collection Scope (100% Host-Verified via Built-In Browser, Dec 8–9, 2026)**
> - **X (`https://x.com/poteto`)**: All 8 X Articles (Jan 2026 – Nov 2026), 38+ prompting/workflow posts & threads (Jul 2025 – Dec 2026), Highlights, Media videos
> - **GitHub `pstack` (`https://github.com/cursor/plugins/tree/main/pstack`)**: 65 skills (41 workflow/utility skills + 24 `principle-*` skills), 22 playbooks, `worker.md`, `eval.md`
> - **Field Manual (`https://poteto.fyi`)**: Interactive Prompt Clinic (8 failure modes), Inverse Pyramid of Trust, 39 curated posts, 14 prompting pitfalls
> - **YouTube Transcripts**:
>   1. *All Code Is Slop (Except Mine) — Lauren Tan, SpaceXSI* (`https://www.youtube.com/watch?v=O_zcc6Xl12g`, 9 chapters)
>   2. *LIVE: Poteto (creator of pstack) on shipping 1,000's of PR's a month at SpaceX* — Matt Pocock (`https://www.youtube.com/watch?v=MN9dGgmLyso`, 6 chapters / 511 segments)
>   3. X Native Video (38m 02s): *here's how i shipped 2,500 PRs last month to production* (`https://x.com/poteto/status/2102050467505430555`) & *tibo.dog music* (`https://x.com/poteto/status/2119313621188849806`)

---

## 1. Core Philosophy: Why Prompting Fails & Where Leverage Lives

Across all 8 articles, both talks, and `pstack`, Lauren's thesis evolves clearly from Jan 2026 (`deepcoding`) to Dec 2026 (`Software Factory` deconstruction & `/no-prose`):

1. **The Two Constant Failure Modes** (*The Complete Guide to pstack Pt. 2*, Sep 2026):
   - **(1) Under- or poorly-specified intent**: *"The bottleneck these days is like the transfer of your intent and your vision to the agent."* (Matt Pocock interview, `0:00`)
   - **(2) Insufficient high-signal context (or polluted context)**: *"Agents generate their outputs based on their inputs... your codebase is one of the largest inputs."* (*All Code Is Slop*, `2:03`)
2. **The Inverse Pyramid of Trust (Most Leverage at Top -> Least at Bottom)** (`poteto.fyi`, X post `2111133080526495985`, Dec 8 7-layer taxonomy `2130046873268334977`):
   1. **Codebase Shape & Architecture**: Deep modules, clear boundaries, making illegal states unrepresentable, deleting dead code/workarounds.
   2. **Static Analysis & Types**: Type systems, custom lint rules whose error messages prescribe the fix, import-boundary rules.
   3. **Testing, Runtime & Formal Verification**: Integration/E2E, property-based testing, fuzzing, deterministic simulation, TLA+/Lean invariants, runtime assertions, custom verification CLIs.
   4. **Prose (`AGENTS.md`, rules, skills, prompts)**: **ONLY for irreducible judgment calls** that deterministic tools cannot enforce — and every line must earn its context window via **blinded ablation evals** (`/no-prose`, Dec 4 post `2128595523787431957`).
   5. **Human Review (Sampling)**: Head chef tasting dishes, not blocking every plate; reviewing verification artifacts (videos, traces, test logs, statecharts) instead of reading every diff line.
3. **Critical Meta-Principle: Unstructured Prose Is a Liability Unless Proven** (`2128593148456898836`, `2128595523787431957`, `pstack/skills/no-prose/SKILL.md`):
   - Bloated prompt rules degrade model performance and waste context.
   - Start from nothing ("start with nothing. don't download any plugins or skills. no AGENTS.md either. just prompt and observe the failure modes", `2065261102888575028`), then codify *only* repeated failure modes — preferring code/types/lints/tests over prose.

---

## 2. Complete Taxonomy of Lauren (`@poteto`)'s Prompting Techniques

### A. Intent Alignment & Prompt Formulation (Before Execution)
| Technique | Source / Skill | Exact Prompt Pattern / Rule |
|---|---|---|
| **In Your Own Words (Restatement)** | `/in-your-own-words`, `2104753484017160650`, Article 1 & 3 | `"Restate in your own words what you think my goals are and what the problem I'm trying to solve is. Don't start executing yet — confirm first."` |
| **Sharpen (Deeper, Not Bigger)** | `/sharpen`, `pstack/skills/sharpen/SKILL.md` | `"I want a deeper version of this task, not a bigger one. Before rewriting it: (1) What a top professional would do that I'm not asking for, (2) Rawest starting material, (3) Specific methods & tools, (4) External proof of correctness."` |
| **Vocabulary Compression (`/reframe`)** | `/reframe`, `2128224903812006072`, Matt Pocock interview | *"You can only ask for what you can imagine."* Use dense technical terms (`linearizability`, `idempotency`, `deadlock freedom`, `liveness`, `fencing token`, `vacuously true`, `perceived latency`, `graceful degradation`) instead of vague adjectives. |
| **Delusional / High-Ambition Framing** | `2126754224843473374`, `poteto.fyi` | Use ambitious framing (`"make this 100x faster"`, `"find all implicit invariants, formally prove them or find counterexamples"`, `"turn every bug we've ever fixed into a property test"`) to break agents out of local-optima bandaid patches. |
| **Tacit Context Elicitation** | Article 1 (*Automate Anything*), `2123159537016533493` | `"Help me figure out what I haven't told you yet. Ask one question at a time about decisions, inputs, checks, and escalation criteria."` |
| **Don't Lead With Your Guess** | Pitfall #3 (`poteto.fyi/en/pstack`) | Describe symptoms and goals first; avoid biasing the agent with an unverified root-cause guess. |

### B. Deep Understanding & Architectural Design (Before Coding)
| Technique | Source / Skill | Exact Prompt Pattern / Rule |
|---|---|---|
| **Name Data Shape & Two-Shape Comparison (`/architect`)** | `/architect`, `poteto-mode/SKILL.md` | *"Code -> name the data shape first."* Trace every touched system, sketch **two distinct architectural shapes** (types, signatures, boundaries), and pick the one where each state has **one owner**, each task has **one way**, and callers need to know least. |
| **Plan Through Code, Not Paper Plans** | Article 3, `playbooks/prototype.md`, `2117437607940681849` | Answer open questions with quick throwaway prototypes or runnable checks rather than abstract paper plans or multi-round abstract adversarial reviews (which overcook PRs with theoretical nitpicks). |
| **Read History & Code Separately (`/how` + `/why` + `/recall`)** | `how/SKILL.md`, `why/SKILL.md`, `recall/SKILL.md` | Separate mechanical reading (`/how` = current architecture) from historical intent (`/why` = commits/PR record, clearly marking inferences vs record). |
| **Quick Fixes Considered Harmful** | `2121646643124809848`, `principle-fix-root-causes`, `/no-comments` | Never apply a bandaid/workaround (`sleep`, `try/catch` swallow, justifying comment) — future agents immediately copy it as precedent. Fix the root cause and delete workaround comments. |

### C. Empirical Execution, Verification & Determinism
| Technique | Source / Skill | Exact Prompt Pattern / Rule |
|---|---|---|
| **"Be Empirical / Prove Empirically"** | `2127183911050690606`, `principle-prove-it-works` | Sprinkle `"be empirical"` / `"prove empirically"` into prompts. Never declare victory off a green build or unit tests alone. Reproduce the failure first, then verify the fix with real runtime/stress/property evidence. |
| **Build the Lever** | `principle-build-the-lever/SKILL.md`, Article 4 & 5 | Extract deterministic work into rerunnable scripts/CLIs/tests (`--dry-run`, structured output, descriptive errors) rather than letting the agent improvise manually every turn. |
| **Encode Lessons in Structure (`/correct`)** | `/correct`, *All Code Is Slop* (`2:03–6:56`), `2089067865098113024` | Convert every discovered bug class into (1) architecture/illegal-state prevention, (2) types/lints, (3) behavioral/property/regression tests — never just a comment or markdown note. |
| **Show Me Your Work & Evidence Labels** | `/show-me-your-work`, `poteto-mode/SKILL.md` | Every claim carries concrete evidence (`file:line`, command output, trace, test result) or an explicit epistemic label (`measured`, `inferred`, `guess`). Never hand the human a check you could run yourself. |
| **Test Behavior, Not Implementation & Non-Vacuous Checks** | `principle-test-behavior-not-implementation`, `create-formal-verification-skill` | Tests/properties must be **able to fail** (non-vacuous: verify they catch broken/buggy behavior) and test observable invariants rather than mocking internals. |

### D. Autonomy, Candor & Output Hygiene
| Technique | Source / Skill | Exact Prompt Pattern / Rule |
|---|---|---|
| **Candor Over Sycophancy** | `poteto-mode/SKILL.md`, `principle-attack-the-premise` | *"No is an acceptable answer. A recommendation is a judgment, not a validation. Agreement is not the default."* |
| **Operator-Aligned Autonomy** | `worker.md`, `principle-never-block-on-the-human` | Make reversible engineering choices autonomously and state what you chose and why; pause only on irreversible destructive actions. |
| **Unslop Communication** | `unslop/SKILL.md`, `poteto-mode/SKILL.md` | Short declarative sentences, active voice, no AI filler (`crucial`, `delve`, `leverage`, `landscape`), lead with what changed and empirical proof. |

### E. Scientific Evaluation of Prompts (`eval.md` & `/no-prose`)
Lauren's exact methodology for testing whether a prompt set actually helps (`pstack/skills/poteto-mode/playbooks/eval.md` & Dec 4 post `2128595523787431957`):
1. **Zero evaluation cues**: Never put `eval`, `test`, `judge`, `experiment`, `rubric`, `score`, `compare`, `benchmark`, `candidate`, or `arena` in any directory, file, or prompt seen by the candidate.
2. **No chain-eliciting cues**: Never ask the candidate to list which prompt rules or skills it applied.
3. **Strict isolation & leak audit**: Separate clean commits/directories differing ONLY in the prompt text; verify zero transcript/filesystem cross-contamination programmatically.
4. **Blinded Judge + Order Swap + Objective Probes**: Strip labels/branches/SHAs; pair automated hidden probe tests with a separate Judge model running **two order-swapped passes** (counting order flips as ties to eliminate position bias) and checking **verbosity bias**.
5. **Pre-registered decision rule**: Decide upfront what margin qualifies as a real win vs noise/overhead.
