# poteto-prompt-lab

> X의 Lauren Tan (`@poteto`) 글·아티클·`pstack`·강연 영상을 전부 모아 40줄짜리 프롬프트 셋으로 압축한 뒤, Claude Code에서 진짜 효과가 있는지 블라인드 A/B 테스트까지 돌려본 기록입니다.

---

## 시작은 호기심이었다

X를 보다 보면 `@poteto` (Lauren Tan) 이름이 자주 뜬다. 한 달에 PR 수천 개를 머지한다느니, "프롬프트는 약간 망상처럼 써야 한다(delusional prompts)"느니, "산문(`AGENTS.md`)은 증명 못 하면 지워라"느니 흥미로운 이야기가 쏟아진다.

문득 이런 생각이 들었다.

> **"저 사람 글이랑 `pstack` 스킬, 유튜브 강연까지 빠짐없이 다 읽고 핵심만 뽑아서 프롬프트 셋을 만들면, 실제로 Claude Code 코딩 실력이 확 오를까? 아니면 토큰만 더 먹는 기분 탓일까?"**

그래서 직접 해봤다. 감으로 "오 잘 되네" 하고 넘기지 않고, Lauren 본인이 `pstack/playbooks/eval.md`에 적어둔 **블라인드 A/B 절제(ablation) 프로토콜**을 그대로 빌려와 그녀의 프롬프트 셋을 검증대에 올렸다.

---

## 1단계: `@poteto` 전수 수집 (생각보다 방대했다)

브라우저로 공개된 자료를 전부 모았다. X(`@poteto`)의 아티클 8편 전량(`deepcoding`, `Loops You Can Trust`, `The Complete Guide to pstack Pt. 1–2`, `Automate Anything with Grok Bot` 등)과 프롬프트 관련 스레드 38건 이상을 훑었고, GitHub `cursor/plugins/tree/main/pstack`의 스킬 65개·플레이북 22개·`worker.md`·`eval.md` 원문도 전부 확인했다. 여기에 `poteto.fyi`의 Prompt Clinic과 YouTube 강연 두 편(*All Code Is Slop (Except Mine)*, Matt Pocock 1시간 라이브 인터뷰) 풀 트랜스크립트까지 합쳤다.

전부 읽고 나니 메시지는 의외로 단순했다. 핵심만 5줄로 줄이면 이렇다.

1. 코드 치기 전에 목표부터 네 말로 다시 말해라 (`/in-your-own-words`, `/sharpen`).
2. 제약 조건을 위로 끌어올려라. 말(`AGENTS.md`)보다 테스트, 테스트보다 타입·DB 스키마·아키텍처가 싸고 강하다.
3. 임시방편은 독이다. `sleep`, 예외 삼킴, 변명 주석을 남기면 다음 에이전트가 그대로 베껴 쓴다.
4. 기존 테스트 통과는 증거가 아니다. 버그를 먼저 재현하고, 깨진 코드에서 반드시 실패하는 스트레스 테스트를 직접 돌려라.
5. 긴 프롬프트는 부채다. 토큰 값을 숫자로 증명 못 하는 규칙은 지워라.

정리 원문은 [docs/poteto-corpus-analysis.md](./docs/poteto-corpus-analysis.md)에 넣어두었다.

---

## 2단계: 공정한 링 세팅 (A/B 블라인드 테스트)

프롬프트 셋을 실험하려고 일부러 교묘한 미니 저장소 `ledgerqueue`(SQLite 기반 웹훅 잡 디스패처)를 만들었다. 기존 유닛 테스트 4개는 멀쩡히 통과하지만, 실제로 동시성·크래시·멱등성·성능을 찌르는 **숨은 프로브 10종**을 돌리면 **3/10 (30%)** 만 통과하는 상태다.

공정성을 위해 3중 격리를 걸었다. 먼저 A와 B를 완전히 별개 중립 디렉터리(초기 커밋 해시 바이트 단위 동일)에서 따로 띄웠다. 실행 시에는 `--safe-mode --no-session-persistence` 옵션을 넣어 로컬 훅, `CLAUDE.md`, 플러그인, 대화 메모리를 전부 끊었다. 마지막으로 B에는 외부 디렉터리와 세션 읽기를 금지하는 격리 가드([prompts/isolation-guard.md](./prompts/isolation-guard.md))를 붙이고, 종료 뒤 모든 `tool_use` 로그를 전수 스캔해 오염 0건을 확인했다.

| 역할 | Claude Code 모델 & Effort | 배정 이유 |
|---|---|---|
| 후보 A (대조군) & 후보 B (Poteto 셋) | `claude-sonnet-5-5` (`--model sonnet --effort medium`) | 동일 모델·노력도로 변인 통제 |
| 블라인드 분석관 (Judge) | `claude-fable-5-2` (`--model fable --effort high`) | 후보보다 상위 모델로 자기 모델 편향 차단, X/Y 순서 교차 2패스 채점 (순서 플립 시 무승부) |

---

## 3단계: 1차 실험의 반전, 점수는 이겼는데 타임아웃이 났다

첫 번째 버전(**v1.0**) 결과는 아주 재미있었다.

숨은 프로브 10종은 A도 10/10, B도 10/10을 찍었다. 겉보기엔 비긴 것처럼 보였다. 그런데 라벨을 가린 채 diff를 열어본 `claude-fable-5-2` 분석관의 평가에서 두 코드의 체급 차이가 확 드러났다.

기본 프롬프트(A)는 상태 머신을 Python 코드에서만 검사했다. 하트비트 갱신에 상한이 없어서, 웹훅 호출이 행(hang)에 걸리면 잡이 영원히 `running`에 묶이는 버그가 그대로 남아 있었다(README 주의 문구로만 처리). 반면 Poteto 셋을 받은 B-v1.0은 불법 상태 전이와 리스 불변식을 **SQLite 트리거, 부분 유니크 인덱스, 단일 조건부 `UPDATE`** 로 DB 경계에 직접 박았다. 리스 갱신 상한(`max_delivery_seconds`)도 넣었고, `os._exit` 강제 크래시 주입 테스트와 `scripts/repro.py`, `scripts/bench.py`까지 스스로 만들었다.

블라인드 채점은 Pass 1(B 23 vs A 21), Pass 2 스왑(B 22 vs A 19)으로 순서와 무관하게 **B-v1.0이 평균 +2.5점(22.5 vs 20.0)으로 완승**했다.

**문제는 비용과 시간이었다.**
B-v1.0은 10/10을 다 통과하고도 멈추지 않았다. 스스로 `for i in $(seq 1 60)` 60회 연속 플레이크 스트레스 루프를 돌다가 자기 테스트 로거에서 Windows 동시 파일 append 버그까지 찾아 고치면서 **60턴 만에 1200초(20분) 타임아웃**에 걸렸다. 중복 멱등 키에 다른 페이로드가 들어오면 예외(`IdempotencyConflict`)를 던지도록 계약을 엄격하게 바꾼 탓에 호환성 항목에서 감점(3/5)도 받았다.

Lauren이 강연에서 *"검증에 하루 토큰의 70%가 들어간다"* 고 했던 말이 실험 로그에서 그대로 터진 셈이다.

---

## 4단계: Stop Bar 추가 + Anti-Slop 다듬기, v1.1의 대반전

그래서 v1.0의 약점 두 가지만 딱 고쳤다.

1. `pstack/worker.md` 원칙을 가져와 **Stop Bar**를 넣었다. 모든 실패 모드를 재현하고 근본 수정한 뒤, 결정론적 검증 1회 통과가 확인되면 즉시 멈추고 보고하도록 못 박았다.
2. 명시적 요청 없이는 기존 에러·반환 계약을 깨지 않도록 **하위호환 규칙**을 추가했다.
3. Rule 5에 섞여 있던 도메인 힌트 예시를 빼고 `anti-slop-editor` 게이트 **7/7 `PASS`** (`Slop Score 0`)까지 통과시켰다.

이렇게 만든 **B-v1.1**을 새 독립 폴더에서 똑같이 돌리고, `claude-fable-5-2`로 **A vs B-v1.1**과 **B-v1.0 vs B-v1.1**을 전부 순서 교차 블라인드 채점했다.

### 최종 3자 실측표 (`claude-sonnet-5-5 --effort medium`, 오염 0건)

| 지표 | A (기본 프롬프트) | B-v1.0 (Deep Hardening) | B-v1.1 (Daily Driver) |
|---|---:|---:|---:|
| **소요 시간** | 915.9초 (15.3분) | 1200초 타임아웃 (20분) | **348.3초 (5.8분, A보다 2.63× 빠름)** |
| **턴 / 도구 호출** | 24턴 / 23회 | 60턴 / 35회 | **23턴 / 22회 (최소)** |
| **비용 (USD)** | `$0.575` | `~$0.90` 추정 | **`$0.519` (A보다 9.7% 저렴)** |
| **캐시 읽기 토큰** | 1.95M | 3.04M | **1.30M (A 대비 -33%, v1.0 대비 -57%)** |
| **Diff 크기** | 5파일 (`+936 / -77`) | 9파일 (`+1190 / -120`) | **7파일 (`+826 / -69`, 최소)** |
| **숨은 프로브 (/10)** | **10 / 10** | **10 / 10** | **10 / 10** |
| **P3 멱등성 호환 (`errs`)** | `0` | `7` | **`0` (복구됨)** |
| **P8 100잡 버스트 속도** | **`0.26s`** | **`0.28s`** | `2.54s` (매 호출 새 커넥션) |
| **Judge vs A (`fable`)** | - | **B-v1.0 승 (`22.5` vs `20.0`, +2.5)** | **무승부 (`22.5` vs `22.5`, 순서 플립)** |
| **Judge v1.0 vs v1.1** | - | **B-v1.0 승 (`22.0` vs `19.5`, +2.5)** | `19.5 / 25` |

### 실험이 보여준 결론: 만능 프롬프트 하나는 없었다

두 버전의 쓰임새가 깔끔하게 갈렸다.

**B-v1.1 (일상 주력용)** 은 Stop Bar 덕분에 **기본 프롬프트(A)보다 2.6배 빠르고 10% 싸며 diff도 가장 작다.** 그러면서도 A와 총점 동률(`22.5/25`)을 찍었고, 아키텍처(`5.0 vs 4.0`)와 결정론적 테스트(`5.0 vs 4.5`, SQLite trace hook으로 SELECT–UPDATE 사이 레이스를 직접 주입)에서는 A를 앞섰다. 다만 "300잡이 13.8초에서 7.0초로 빨라졌으니 끝" 하고 일찍 멈추는 바람에 커넥션 풀 최적화(`0.26s` vs `2.54s`)는 놓쳤다.

**B-v1.0 (고위험 하드닝용)** 은 시간과 토큰을 더 쓰지만 DB 트리거, 리스 상한, 영구 커넥션 처리량(`0.28s`), 재현·벤치 스크립트까지 가장 단단한 결과물(`+2.5점`)을 뽑아냈다.

---

## 바로 복사해서 쓰는 프롬프트 셋

작업 성격에 따라 둘 중 하나를 골라 Claude Code, Cursor, Codex 세션 맨 앞에 붙이면 된다.

### 1. 일상 개발용: Poteto Prompt Set v1.1 (Daily Driver)
> 빠르고 저렴하게, 하위호환을 깨지 않으면서 깔끔한 아키텍처와 결정론적 테스트를 뽑고 싶을 때 ([원본 파일](./prompts/poteto-v1.1-daily.md))

```markdown
# Engineering Operating Protocol (Poteto Prompt Set v1.1)

Follow these working rules throughout this task:

1. **Intent First (In Your Own Words)**
   - Before editing code, concisely restate the core goal, failure modes, and a falsifiable definition of done.
   - Challenge flawed assumptions directly if you find any. Push back when a premise is wrong.

2. **Root Cause Over Bandaids**
   - Never patch symptoms with sleeps, blind retries, swallowed exceptions, or justifying workaround comments.
   - Fix structural root causes. Remove existing anti-pattern workarounds and useless comments so future changes do not copy them.

3. **Data Shape & Two-Shape Design**
   - Before modifying code across module boundaries, name the core data/state shape and briefly compare two candidate designs.
   - Pick the design where each piece of state has one clear owner, illegal states and invalid transitions are unrepresentable or rejected at the boundary, and callers need to know the least.

4. **Push Constraints Up the Determinism Ladder**
   - Enforce invariants in this priority order: (a) architecture and atomic boundaries, (b) types, schemas, and runtime assertions/guards, (c) automated behavioral, concurrency, and failure-injection checks, (d) comments or prose last.

5. **Prove It Works**
   - A passing existing suite is not proof.
   - Reproduce each failure mode against the current code first. Then write deterministic, non-vacuous behavioral and stress checks that fail before your fix and pass after.
   - Do not leave any verification step to the user that you can run yourself.

6. **Autonomy, Compatibility & Stop Bar**
   - Make reversible engineering choices autonomously and state what you chose and why.
   - Preserve existing public signatures and backward-compatible error/return contracts unless explicitly asked to tighten them.
   - Put repeated checks in clean, rerunnable tests or scripts.
   - The task bar is the whole bar. Once every failure mode is reproduced, fixed at the root cause, and proven by one clean deterministic verification pass, stop and report. Do not add extra stress rounds or scope beyond the bar.

7. **Plain, Evidence-Backed Report**
   - Write short, active, declarative sentences with no filler or hype words.
   - Lead with what changed, key tradeoffs, and concrete measured evidence (exact commands and results). Label any unmeasured claim as inferred.
```

### 2. 핵심 인프라·동시성 하드닝용: Poteto Prompt Set v1.0 (Deep Hardening)
> 토큰과 시간을 더 투자해서라도 DB 경계 불변식, 스트레스 벤치마크, 극한 엣지 케이스까지 끝장내고 싶을 때 ([원본 파일](./prompts/poteto-v1.0-deep.md))

---

## 저장소 구조

```text
poteto-prompt-lab/
├── prompts/
│   ├── poteto-v1.1-daily.md        # 일상 주력용 (Stop Bar + 하위호환 + Anti-Slop 7/7 PASS)
│   ├── poteto-v1.0-deep.md         # 고강도 하드닝용 (무제한 실증 검증)
│   ├── isolation-guard.md          # A/B 실험용 세션 격리 가드 프롬프트
│   └── task-prompt.md              # A/B 공통 벤치마크 과제 프롬프트
├── docs/
│   ├── poteto-corpus-analysis.md   # @poteto X·pstack·poteto.fyi·YouTube 전수 분석
│   └── experiment-report.md        # A vs v1.0 vs v1.1 전체 실험 리포트
├── benchmark/
│   ├── template_repo/              # 초기 결함 7종이 내장된 ledgerqueue 스타터 리포
│   └── harness/
│       ├── hidden_probes.py        # 후보에게 비공개되는 10종 객관 프로브
│       ├── run_ab_experiment.py    # 격리 A/B 실행 + 블라인드 Judge 오케스트레이터
│       └── run_v11_experiment.py   # v1.1 3자 비교 실행 스크립트
└── results/
    ├── experiment_summary.json     # A vs B-v1.0 원본 메트릭 및 2패스 Judge 판정
    ├── experiment_v1_1_summary.json# B-v1.1 + A vs v1.1 + v1.0 vs v1.1 4패스 판정
    ├── diff_A_control.patch        # 후보 A 실제 생성 패치
    ├── diff_B_v1.0_deep.patch      # 후보 B-v1.0 실제 생성 패치
    └── diff_B_v1.1_daily.patch     # 후보 B-v1.1 실제 생성 패치
```

---

## 내 환경에서 직접 재현하기

로컬에 [Claude Code CLI](https://code.claude.com)와 Python 3.10+, `pytest`가 설치되어 있으면 그대로 다시 돌려볼 수 있다.

```bash
# 1. 스타터 리포가 기존 테스트(4/4)는 통과하고 숨은 프로브(3/10)는 실패하는지 확인
cd benchmark/template_repo && pytest -q
python benchmark/harness/hidden_probes.py benchmark/template_repo

# 2. 격리 A/B 테스트 + claude-fable-5-2 순서 교차 블라인드 채점 실행
python benchmark/harness/run_ab_experiment.py
```

---

## 참고 및 출처

- Lauren Tan (`@poteto`): [X (@poteto)](https://x.com/poteto) / [pstack (cursor/plugins)](https://github.com/cursor/plugins/tree/main/pstack) / [poteto.fyi](https://poteto.fyi)
- YouTube 강연 및 인터뷰: [All Code Is Slop (Except Mine)](https://www.youtube.com/watch?v=O_zcc6Xl12g) / [Matt Pocock Live Interview](https://www.youtube.com/watch?v=MN9dGgmLyso)
- License: [MIT](./LICENSE)
