# Memory architecture audit (cairn)

- **Date:** 2026-12-17
- **Target:** `ai-pc-assistant-v2/ai-pc-assistant`
- **Method:** `cairn-memory-architecture` audit, scored against the skill's 10 criteria.
- **Command:** `python <skill-dir>/scripts/audit_memory.py --project .` was attempted; this install of the skill ships only `SKILL.md` (no `scripts/` or `references/`), and no copy of `audit_memory.py` exists on this machine, so the deterministic script could not run. Every criterion below was checked by hand with the commands and file reads cited in its evidence cell.
- **Memory surface note:** no `CLAUDE.md`, `AGENTS.md` or `MEMORY.md` exists in the repo. The agent-facing memory surface is `PROJECT_PLAN.md`, `README.md` and `docs/`.

## Score before

Items out of scope are marked N/A and the score is rescaled over the rest.

| # | Criterion | Before | Evidence |
|---|---|---|---|
| 1 | Global file universal only | N/A | The global file lives outside the repo; not part of this audit. |
| 2 | Root `CLAUDE.md` / `AGENTS.md` exists and is tracked | 0 | `Get-ChildItem CLAUDE.md, AGENTS.md` → nothing. |
| 3 | Folder or path-scoped files only where an invariant exists | 0.5 | None exist, so no dead scope, but no local invariant is written down either. |
| 4 | Memory index under budget, nothing orphaned | 0 | No `MEMORY.md` and no docs index; `docs/` is a folder listing, not an index. |
| 5 | One fact per memory file | N/A | No memory files exist; the docs are project docs, not memories. |
| 6 | Registry for repeated work, one current direction, closed-questions ledger | 0.5 | `PROJECT_PLAN.md` has one tracker and a research log; there is no closed-questions ledger. |
| 7 | Every pointer resolves, and a gate that runs proves it | 0 | No walk-test gate. Backticked paths in `PROJECT_PLAN.md` are mostly live, but nothing enforces it. |
| 8 | Documents declare authority and status | 0 | No frontmatter anywhere in `docs/`. |
| 9 | Generated views enforce invariants; costly invariants enforced | 0 | No generated view, no hook or CI rule. |
| 10 | Private/tracked split verified, decision records have history | 0.5 | `PROJECT_PLAN.md` is tracked in git; there are no private docs to split. |

**Score before: 1.9 / 10** (1.5 of 8 in-scope points).

## Three highest-value fixes

1. **A `docs/INDEX.md` with one hook line per document.** Cost: low (one file, kept honest by a test). It turns `docs/` from a folder you must scan into a router.
2. **A running walk test.** Cost: low (part of `tests/test_docs_memory.py`). Without it the index rots the first time a doc is renamed.
3. **A root agent file with pointers only.** Cost: low (about ten lines). This is the one fix the plan did not take; it is recommended next, not done here.

## After

| # | Criterion | After | Evidence |
|---|---|---|---|
| 1 | Global file universal only | N/A | Outside the repo. |
| 2 | Root `CLAUDE.md` / `AGENTS.md` exists and is tracked | 0 | Still none; recommended below, not added by this plan. |
| 3 | Folder or path-scoped files only where an invariant exists | 0.5 | None exist; nothing dead, nothing scoped. |
| 4 | Memory index under budget, nothing orphaned | 1 | `docs/INDEX.md` lists every doc with a hook line; `tests/test_docs_memory.py` proves it is complete. |
| 5 | One fact per memory file | N/A | No memory files. |
| 6 | Registry for repeated work, one current direction, closed-questions ledger | 0.5 | `PROJECT_PLAN.md` keeps one tracker and points at the evidence; still no closed-questions ledger. |
| 7 | Every pointer resolves, and a gate that runs proves it | 1 | The walk test runs in the normal suite (`pytest tests`). |
| 8 | Documents declare authority and status | 0 | No frontmatter. |
| 9 | Generated views enforce invariants; costly invariants enforced | 0 | No generated view or hook. |
| 10 | Private/tracked split verified, decision records have history | 0.5 | `PROJECT_PLAN.md` is tracked; no private docs. |

**Score after: 4.4 / 10** (3.5 of 8 in-scope points, up from 1.9).

### What moved

- 30 root QA artifacts (21 `.pytest_*.txt`, `pytest_ui.log`, 3 `out*.txt`,
  `suite_after_report.txt`, 3 `fix_v4*.py`, `show.py`) moved to `docs/qa/archive/`; the repo
  root now holds only source, installers and the two top-level docs.

### What was trimmed

- `PROJECT_PLAN.md`: removed the stale "astryx CLI is not installed" claim (phase 0 and the
  decision log), the "~300 tests" count, and the hand-typed `main_window.py` line count.
  Added one evidence pointer to `docs/INDEX.md`.
- `README.md`: the test command is now `.venv\Scripts\python.exe -m pytest tests`, the stale
  test count is gone, and the root essentials plus the docs index are named.

### What was left, and why

- **No root `AGENTS.md`.** The highest-value remaining fix (criterion 2) but out of this
  plan's scope: one file with pointers only, about ten lines. Recommended next.
- **No closed-questions ledger** (criterion 6). The decision log covers the big calls; a
  ledger of rejected options is worth it once decisions start repeating.
- **No frontmatter** (criterion 8). Worth it when the doc count grows past this repo's size.

The rule for new docs: add the row to `docs/INDEX.md` in the same change, or
`tests/test_docs_memory.py` fails.

