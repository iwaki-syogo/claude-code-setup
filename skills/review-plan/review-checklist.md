# Review Checklist

## 1. Completeness Check (漏れ・抜けチェッカー)

**Responsibility boundary**: Focus on "what is missing." Do not judge correctness of existing steps.

### General checklist
- [ ] All prerequisite steps are listed (environment setup, dependency installation, configuration)
- [ ] Each step has clear input and expected output
- [ ] Edge cases are considered (empty data, large data, null values, network errors, timeouts)
- [ ] Error handling is planned for each step that can fail
- [ ] A test/verification plan exists (unit test, integration test, or manual verification)
- [ ] Rollback plan exists (how to undo changes if something goes wrong)
- [ ] Migration steps are included if data schema changes
- [ ] Performance impact is considered for data-heavy operations
- [ ] Affected files are explicitly listed

### CLAUDE.md rule mapping
| Check item | CLAUDE.md rule |
|---|---|
| Verification plan exists | "4. Completion verification" - prove it works before marking done |
| Rollback plan | "6. Autonomous bug fix" - lateral investigation |
| Test plan | "4. Completion verification" - run tests, check logs |

### By plan type

**New feature**:
- [ ] UI/UX specification is clear enough to implement
- [ ] Data model / API contract is defined
- [ ] Access control / permissions considered

**Bug fix**:
- [ ] Root cause analysis is included (not just symptom fix)
- [ ] Why-why analysis (5 Whys) is applied
- [ ] Lateral investigation: similar bugs searched across the project
- [ ] Prevention measures are proposed (project-level + global-level)

**Refactoring**:
- [ ] Before/after behavior equivalence is verified
- [ ] Dependent code is identified and updated
- [ ] No test regression

---

## 2. Consistency Check (整合性チェッカー)

**Responsibility boundary**: Focus on "do existing steps contradict each other." Do not read the codebase.

### General checklist
- [ ] Steps are in correct dependency order (A must complete before B starts)
- [ ] File names/paths are consistent across all steps
- [ ] Variable names / function names used consistently
- [ ] The goal stated in Context matches what the steps actually achieve
- [ ] The list of "files to modify" matches files actually touched in each step
- [ ] No circular dependencies between steps
- [ ] Terminology is used consistently (no mixing of synonyms for the same concept)
- [ ] If the plan references specific versions/APIs, they are consistent throughout
- [ ] Verification section tests what the implementation section actually builds

### CLAUDE.md rule mapping
| Check item | CLAUDE.md rule |
|---|---|
| Goal-step alignment | "1. Plan mode" - reduce ambiguity with detailed specs |
| Consistent terminology | "5. Balanced beauty" - clean solution |

---

## 3. Feasibility Check (実現可能性チェッカー)

**Responsibility boundary**: Focus on "do the plan's assumptions match reality." MUST use Glob/Grep to verify.

### General checklist
- [ ] Referenced file paths exist (verify with Glob)
- [ ] Referenced functions/classes exist (verify with Grep)
- [ ] Referenced APIs/endpoints are available and not deprecated
- [ ] Library/framework versions are compatible
- [ ] Assumptions about existing code behavior are correct (Read the code)
- [ ] The technical approach is sound for the scale/requirements
- [ ] No reliance on features that don't exist yet
- [ ] Build/compile constraints are met

### CLAUDE.md rule mapping
| Check item | CLAUDE.md rule |
|---|---|
| Verify before recommending | Memory system rule: "check the file exists" before recommending |
| Technical soundness | "Core principles" - simplicity first, minimize impact |

### When codebase is unavailable (new project)
- Skip file/function existence checks
- Focus on: API availability, library compatibility, technical approach soundness
- Report: "New project - code existence checks skipped"

---

## 4. Risk & Pitfall Check (リスク・落とし穴チェッカー)

**Responsibility boundary**: Focus on "what could go wrong if this plan is executed." Also judge CLAUDE.md compliance.

### General checklist
- [ ] Side effects on other features/modules identified
- [ ] Global state changes documented
- [ ] Performance risks (N+1 queries, unnecessary re-renders, large bundle size)
- [ ] Security risks (input validation, auth/authz gaps, secret exposure)
- [ ] Race conditions or timing issues
- [ ] Data loss risks (destructive operations without backup)
- [ ] Breaking changes for existing users/APIs
- [ ] External dependency risks (third-party service downtime, API rate limits)

### CLAUDE.md compliance check
| CLAUDE.md rule | How to check | Report format |
|---|---|---|
| Why-why analysis (5 Whys) | Bug fix plan: does it trace root cause with evidence chain? | Applied / Not applied (required for bug fix) |
| Verification step | Is there a "prove it works" step? | Present / Missing |
| Simplicity principle | Are there unnecessary abstractions or over-engineering? | OK / Over-engineered concern |
| Lateral investigation | For bug fixes: does it search for similar issues? | Present / Missing |
| No test data in prod | Does the plan clean up test data? | OK / Risk of test data left |

### CLAUDE.md compliance judgment criteria

**Why-why analysis**:
- APPLIED: The plan includes a causal chain (Why1 -> Why2 -> ...) with evidence at each level
- NOT APPLIED: Only direct cause is mentioned, or fix is applied without understanding root cause
- N/A: Plan is not a bug fix

**Verification step**:
- PRESENT: Explicit step like "run tests", "verify in simulator", "check build"
- MISSING: Plan ends at "implement" without verification

**Simplicity**:
- OK: Each step is necessary, no speculative abstractions
- CONCERN: Unnecessary helper classes, premature abstractions, feature flags for one-time changes

**Lateral investigation**:
- PRESENT: Step like "search for similar patterns across the project"
- MISSING: Fix is applied to one location without checking for similar issues

---

## 5. Cross-model Review (Plan) — Codex (オプション)

**Responsibility boundary**: Focus on "findings that a Claude-family reviewer would likely miss" — concurrency, edge cases, performance cliffs, alternative architectures, test-strategy gaps. Do NOT duplicate checks 1–4.

**Invocation**: Always via `~/.claude/scripts/codex-review.sh` (never call `codex exec` directly from the sub-agent). Prompt template lives at `~/.claude/skills/review-plan/codex-prompt.ja.md`.

**Auto-skip conditions**:
- `REVIEW_PLAN_SKIP_CODEX=1`
- `CI=true`
- `codex` CLI not installed / not logged in
- Secret pattern detected in prompt (helper refuses to send)

**Output handling**:
- Helper writes a 4-line STATUS header (STATUS/CODEX_VERSION/TIMESTAMP/`---`) before the body — always parse it.
- STATUS ≠ OK → report the reason and return no findings. Never silent-fail.
- STATUS = OK → normalize the Codex body into the same 5-field format (Issue / Location / Detail / Suggestion / Priority) used by the other sub-agents.
- Escape `-->` in Codex text to `-- >` before embedding into the reviewed plan (HTML comment injection defence).

### Focus for Codex (priority order)

1. Concurrency / ordering / TOCTOU / race conditions
2. Edge cases (empty, null, very large, boundary, locale, unicode)
3. Performance cliffs (N+1, unbounded loops, stampedes, worst-case memory)
4. Alternative implementation approaches that are simpler or safer
5. Test-strategy weaknesses (flakiness, over-mocking, missing failure injection)
6. Operational surprises (retry storms, silent fallbacks, observability holes)

### Not in scope for Codex

- Missing obvious steps (that's Completeness).
- Contradictions between steps (that's Consistency).
- File/function existence checks (that's Feasibility).
- Generic "add tests / docs / rollback" without concrete evidence.

---

## Sub-agent responsibility boundary summary

| Perspective | IN scope | OUT of scope |
|---|---|---|
| Completeness | Missing steps, missing edge cases, missing tests | Correctness of existing steps |
| Consistency | Contradictions between steps, dependency order | Whether code actually works |
| Feasibility | Reality check via codebase search | Whether steps contradict each other |
| Risk | What could go wrong, CLAUDE.md compliance | What is missing (that's completeness) |
| Cross-model (Codex) | Concurrency, edge cases, performance, alt-approach, test-strategy weaknesses | Anything already covered by checks 1–4 |
