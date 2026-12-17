# astryx token vocabulary → Flux launcher palette

Reference vocabulary: `@astryxdesign/cli` **0.7.25** (`astryx docs tokens`), used as a
naming/scale reference only. The launcher stays PySide6; no astryx runtime or React
components are pulled in.

## Semantic colours (`theme.SEMANTIC`)

Each public token resolves through `theme.token(name)` to the active theme global
(set by `apply_theme`), so every palette inherits the same semantic surface.

| astryx token | launcher theme global | role |
|---|---|---|
| `--color-background-body` | `BG` | window / dialog background |
| `--color-background-surface` | `SURFACE` | raised panels, notes editor, list surface |
| `--color-background-card` | `PANEL_TOP` | top of panel gradient, tooltip, menu card |
| `--color-background-muted` | `SURFACE_2` | secondary card, dropdown, toast, active pill fill |
| `--color-text-primary` | `TEXT` | titles, body copy, input text |
| `--color-text-secondary` | `MUTED` | subtitles, hints, captions, labels |
| `--color-text-accent` | `ACCENT` | accent text, glyph ink, focus ring |
| `--color-text-secondary-muted` | `HEADER` | section headers, group titles |
| `--color-border` | `BORDER` | dividers, control outlines, card strokes |
| `--color-border-emphasized` | `SELECT` | selected/hover emphasis, primary button fill |
| `--color-accent` | `ACCENT` | same fill as the accent text token |
| `--color-on-accent` | `BG` | text/glyph placed on an accent fill |
| `--color-danger` | `DANGER` | destructive actions, error copy |
| `--color-warning` | `FOLDER` | folder/warning glyph and amber accents |

## Scale tokens

| astryx token | launcher constant | values |
|---|---|---|
| `--border-width` | `theme.BORDER_WIDTH` | `1` px |
| `--radius-inner` | `theme.RADIUS["inner"]` / `theme.radius("inner")` | `6` px |
| `--radius-element` | `theme.RADIUS["element"]` / `theme.radius("element")` | `8` px |
| `--radius-container` | `theme.RADIUS["container"]` / `theme.radius("container")` | `12` px |
| `--radius-page` | `theme.RADIUS["page"]` / `theme.radius("page")` | `16` px |
| `--radius-full` | `theme.RADIUS["full"]` / `theme.radius("full")` | `999` px |
| `--spacing-0` … `--spacing-8` | `theme.SPACE["0"…"8"]` / `theme.space(step)` | `0, 4, 8, 12, 16, 24, 32, 48` px |
| `--size-element-sm` / `-md` / `-lg` | mapped to `theme.TYPE` control heights (30 px controls) | see `theme.TYPE` |
| `--text-body-size` / label / heading sizes | `theme.TYPE` / `theme.type_px(name)` | caption 11, label 12, body 13, title 15, heading 17 px |
| `--duration-fast` / base / slow | `theme.MOTION_MS` | fast 120, base 180, slow 260 ms |
| `--font-weight-semibold` | QSS `font-weight: 600` | titles, group labels, primary buttons |
| `--color-border-control` | `theme.BORDER` (control outline) | inputs, checkboxes, combos |
| `--color-text-secondary` on muted surface | `MUTED` on `SURFACE_2` | captions inside cards |

## Not adopted

- `--size-element-*` as standalone size tokens: control heights stay explicit
  (30 px) in the Qt stylesheet; `theme.TYPE` covers text sizes only.
- `--shadow-*` elevation shadows: Windows/Qt focus is on flat glass and
  border contrast; shadows are not part of the launcher palette.
- astryx React components, StyleX, `dataVars` chart ramps: the launcher is
  Python/PySide6 and ships no chart surface.
- Automatic `light-dark()` switching: palettes are explicit theme ids chosen by
  the operator (`theme.apply_theme`).

## Contrast floor

`tests/test_theme_tokens.py` verifies WCAG ratios across all ten palettes:
`TEXT` on `BG` ≥ 7.0, `MUTED` on `BG` ≥ 4.5, `TEXT` on `SURFACE` ≥ 7.0,
`MUTED` on `SURFACE` ≥ 4.5.
