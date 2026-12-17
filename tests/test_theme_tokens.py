"""astryx-vocabulary design tokens: semantic colours, scales and contrast floors."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from pcassistant.core.settings import DEFAULT_THEME
from pcassistant.ui import theme

DOC = Path(__file__).resolve().parents[1] / "docs" / "design" / "astryx-mapping.md"


@pytest.fixture(autouse=True)
def _restore_default_theme():
    yield
    theme.apply_theme(DEFAULT_THEME)


def test_every_semantic_token_resolves_in_every_theme():
    for tid in theme.theme_ids():
        theme.apply_theme(tid)
        for key in theme.SEMANTIC:
            assert theme.token(key) == getattr(theme, theme.SEMANTIC[key]), (tid, key)
        assert theme.token("--color-accent") == theme.ACCENT


def test_all_palettes_define_every_semantic_backing_key():
    for tid, palette in theme._PALETTES.items():
        for backing in set(theme.SEMANTIC.values()):
            assert backing in palette, (tid, backing)


def test_token_unknown_raises_key_error():
    with pytest.raises(KeyError):
        theme.token("--color-does-not-exist")


def test_scales_are_exposed():
    assert theme.radius("element") == theme.RADIUS["element"] == 8
    assert theme.radius("container") == 12
    assert theme.space("3") == 12
    assert theme.type_px("body") == 13
    assert set(theme.TYPE) == {"caption", "label", "body", "title", "heading"}
    assert set(theme.MOTION_MS) == {"fast", "base", "slow"}
    assert theme.BORDER_WIDTH == 1


def _rgb(value: str) -> tuple[int, int, int]:
    h = value.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _luminance(value: str) -> float:
    def chan(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (chan(c) for c in _rgb(value))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_contrast_floor_all_themes():
    failures = []
    for tid, p in theme._PALETTES.items():
        checks = (
            ("TEXT", p["BG"], 7.0),
            ("MUTED", p["BG"], 4.5),
            ("TEXT", p["SURFACE"], 7.0),
            ("MUTED", p["SURFACE"], 4.5),
        )
        for key, bg, floor in checks:
            ratio = _contrast(p[key], bg)
            if ratio < floor:
                failures.append(f"{tid}: {key} on {bg} is {ratio:.2f} (< {floor})")
    assert not failures, "\n".join(failures)


def test_mapping_doc_lists_every_semantic_token():
    assert DOC.exists(), f"missing {DOC}"
    text = DOC.read_text(encoding="utf-8")
    for key in theme.SEMANTIC:
        assert key in text, f"mapping doc omits {key}"
    assert "@astryxdesign/cli" in text and "0.7.25" in text
    # The "not adopted" list is part of the mapping contract.
    assert "--size-element" in text and "not adopted" in text.lower()
