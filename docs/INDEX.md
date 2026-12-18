# Docs index

One line per document: what it is, and when to read it. Every path here resolves, and
`tests/test_docs_memory.py` fails when a doc under `docs/` is missing from this table.
A new doc gets a row in the same change that adds it.

| Path | What it holds | When to read it |
|---|---|---|
| `PROJECT_PLAN.md` | Tracker and source of truth: phases, task tracker, decisions, risks | Before starting any work in this repo |
| `docs/superpowers/specs/*` | Feature and design specs | Before changing a surface a spec describes |
| `docs/superpowers/plans/*` | Implementation plans written from the specs | While executing the matching plan |
| `docs/design/astryx-mapping.md` | Launcher tokens mapped to the astryx vocabulary | Before adding or renaming a design token |
| `docs/research/launcher-research.md` | Dated Raycast / Alfred / Spotlight research and what it changed | Before a launcher UX decision |
| `docs/qa/baseline.md` | Full-suite baseline at the start of the overhaul | When a test fails and you need the known-red list |
| `docs/qa/break-ui-baseline.md` | Hostile-row paint findings before the redesign | Comparing against `docs/qa/break-ui-post.md` |
| `docs/qa/break-ui-post.md` | Hostile-row paint findings after the redesign; open P0/P1 count | Before shipping a row-painter change |
| `docs/qa/motion-audit.md` | Every animation, its duration and its reduced-motion behaviour | Before adding or changing motion |
| `docs/qa/memory-audit.md` | The docs/memory architecture, scored before and after | When deciding where a new fact belongs |
| `docs/qa/final.md` | Final QA: full-suite result, shot list, break-UI, classification metric, test count | When checking the overhaul's closing evidence |
| `docs/qa/golden/index.html` | Golden visual matrix gallery (17 frames: 600/820 × 100%/200% × midnight/light × results/settings + motion off) | When reviewing a visual change before shipping |
| `docs/digup-integration.md` | DigUp integration notes | Before touching the dig-up path |
| `docs/qa/archive/` | Old pytest logs and scratch fix scripts, kept for history and excluded from the index-completeness check | Only when digging into an old run |
