# Launcher research: Raycast, Alfred, Spotlight

- **Accessed:** 2026-12-17
- **X (Twitter) check:** `Get-Command xurl` on 2026-12-17 returned nothing, so the X API was unavailable and no X posts were read. Everything below comes from public web pages gathered with Firecrawl.
- **Rule for this table:** a row is kept only if its link was actually gathered; nothing is cited from memory.

| Date | Source | Link | Love | Hate | Action in this plan |
|---|---|---|---|---|---|
| 2025-10-21 | Nihal Shah, *Alfred vs Raycast: The Ultimate Launcher Face-Off*, Medium | https://medium.com/the-mac-alchemist/alfred-vs-raycast-the-ultimate-launcher-face-off-855dc0afec89 | Raycast clipboard history UI (big previews, timestamps, filters, pin, image text extraction) and its snippets management UI | Raycast's slight search latency and the extra step to enter file-search mode; Alfred workflows are messy and partly paywalled | Keep clipboard previews and pins; keep one-key Files mode; Tasks 5 (ranking and filter truth), 8-10 (readability, tokens), 12 (row layout) |
| 2026-12-17 (accessed) | r/macapps, *Alfred is fantastic (review from a longtime user)* | https://www.reddit.com/r/macapps/comments/1shyivb/alfred_is_fantastic_review_from_a_longtime_user/ | Stability and being ultra-lightweight | none stated | No new runtime dependencies; no per-keystroke animation (Task 11) |
| 2026-12-17 (accessed) | r/macapps, *Raycast vs Alfred vs Spotlight after Tahoe* | https://www.reddit.com/r/macapps/comments/1t6wz22/raycast_vs_alfred_vs_spotlight_after_tahoe_what/ | Raycast for launching and snippets, Alfred for automation chaining, Spotlight for general search | none stated; the split shows no single tool wins every job | The launcher's primary job (instant app launch) outranks everything; exact-name escape hatch (Task 5) |
| 2026-12-17 (accessed) | MacRumors forums, *Raycast vs Alfred* | https://forums.macrumors.com/threads/raycast-vs-alfred.2443546/ | none stated | Worse text readability than Alfred; slower at basic tasks | Contrast floors of at least 7/4.5 (Task 8); typography tokens (Task 10) |
| 2026-12-17 (accessed) | r/raycastapp, *Raycast performance on Windows* | https://www.reddit.com/r/raycastapp/comments/1mltp48/raycast_performance_on_windows/ | none stated | RAM and CPU spikes, slowdowns | Classification cached, model background-only (Tasks 3-4); no animation on keystrokes (Task 11) |
| 2026-12-17 (accessed) | r/raycastapp, *Raycast Windows is extremely slow since the last update* | https://www.reddit.com/r/raycastapp/comments/1timhok/raycast_windows_is_extremely_slow_since_the_last/ | none stated | Recurring Windows performance regressions | Cached index plus lazy model; measure that scan cost is unchanged |
| 2026-12-17 (accessed) | TidBITS Talk, *Spotlight in OS 26 not indexing all files* | https://talk.tidbits.com/t/spotlight-in-os-26-not-indexing-all-files/32065 | none stated | Indexing gaps; web results outranking local files | Deterministic local classification, provenance shown in `details`, exact-name launch guaranteed (Tasks 3-5) |
| 2026-12-17 (accessed) | r/MacOS, *What is going on with the Spotlight Search in macOS Tahoe 26.3??* | https://www.reddit.com/r/MacOS/comments/1rccgy1/what_is_going_on_with_the_spotlight_search_in/ | none stated | Buggy search | Break-UI and motion tests guard regressions (Tasks 2, 12) |
| 2026-12-17 (accessed) | PCMag opinion, *WWDC 2025 macOS Tahoe Spotlight search updates* | https://www.pcmag.com/opinions/wwdc-2025-macos-tahoe-spotlight-search-updates | Spotlight Actions and Clipboard | Windows Search's weakness, as the article frames it | Every built-in feature searchable by name (`test_features.py` plus Task 6 icons) |

## Applied

- **Task 2 / 12:** hostile-input and regression guards for search and row layout.
- **Tasks 3-5:** deterministic classification with provenance, background-only model fallback, helper filtering, exact-name launch.
- **Task 6:** every built-in feature has a searchable name and a unique glyph.
- **Tasks 8-10:** contrast floors, typography and geometry tokens, readable rows at every width.
- **Task 11:** no motion on keystrokes; all motion collapses under reduced motion.
