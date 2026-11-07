# Output Template

## Modified plan file format

When generating the reviewed plan, use the following structure:

```markdown
# {original title} (reviewed)

<!-- REVIEW: Reviewed and improved by /review-plan on {YYYY-MM-DD} -->
<!-- REVIEW: Critical: {N}, High: {N}, Medium: {N}, Low: {N} -->
<!-- REVIEW: Codex status: {STATUS} (version {CODEX_VERSION}) -->

## Context
{original context, supplemented if needed}

{preserve original section structure, apply fixes inline}

## CLAUDE.md compliance
- Why-why analysis: {status} {detail}
- Verification step: {status} {detail}
- Simplicity: {status} {detail}
- Lateral investigation: {status} {detail}

## Review summary
| # | Perspective | Priority | Issue | Resolution |
|---|------------|----------|-------|------------|
| 1 | {name} | {Critical/High/Medium/Low} | {description} | {what was changed} |
| ... | ... | ... | ... | ... |

Perspective values MUST be one of:
  Completeness | Consistency | Feasibility | Risk | Cross-model (Codex)

## Codex Review Status
- STATUS: {OK | SKIPPED_NOT_INSTALLED | SKIPPED_NOT_LOGGED_IN | SKIPPED_CI | SKIPPED_EMPTY | ERROR_TIMEOUT | ERROR_AUTH | ERROR_SECRET_DETECTED | ERROR_OTHER | RATE_LIMITED | DISABLED_BY_ENV}
- Codex version: {CODEX_VERSION or "n/a"}
- Timestamp: {ISO8601 UTC or "n/a"}
- Findings: {N}  (0 if skipped/error)
- Reason (if not OK): {one-line reason from the helper}
```

## Inline comment format

When modifying the plan, insert HTML comments to mark changes:

```markdown
## Step 3: Run tests <!-- REVIEW [Critical]: Added - original plan had no verification step -->

Run unit tests and verify build:
...

## Step 2: Update database schema <!-- REVIEW [High]: Reordered - was step 4, but step 3 depends on schema changes -->

...
```

## Priority-based application rules

### Critical
- Modify the plan body directly
- Add `<!-- REVIEW [Critical]: reason -->` comment
- Include in summary table

### High
- Modify the plan body directly
- Add `<!-- REVIEW [High]: reason -->` comment
- Include in summary table

### Medium
- Add `<!-- REVIEW [Medium]: reason -->` comment in body (no body modification)
- Include in summary table

### Low
- Include in summary table only (no body modification, no comment)

## Conversation summary format

Display this to the user after review:

```markdown
## /review-plan completed

**Plan file**: {file_path}
**Issues found**: {total} ({critical} critical, {high} high, {medium} medium, {low} low)

### Critical / High issues
{list of critical and high issues with one-line descriptions}

### CLAUDE.md compliance
| Rule | Status |
|------|--------|
| Why-why analysis | {status} |
| Verification step | {status} |
| Simplicity | {status} |
| Lateral investigation | {status} |

### Codex Review Status
- STATUS: {STATUS value}
- Version: {CODEX_VERSION or "n/a"}
- Findings: {N}
- Reason: {one-line reason if not OK, else "—"}

**Modified plan written to**: {output_path}
```

## Skip semantics (never silent-fail)

When Codex review does not produce findings (SKIPPED_* / ERROR_* / RATE_LIMITED / DISABLED_BY_ENV), still:
- Include the Codex Review Status block in both the plan file and the conversation summary.
- Set Perspective count to 4 in the summary table (not 5) — do not list a fake "Codex: no issues" row.
- If RATE_LIMITED, emit a visible warning in the conversation summary recommending `REVIEW_PLAN_SKIP_CODEX=1` until the window resets.
