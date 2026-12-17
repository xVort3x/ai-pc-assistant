"""Deterministic classification of the app index.

The index must tell the truth about what each entry is (user app, document, helper,
system binary) without a network call or model for the confident majority. Provenance is
cached inside ``AppEntry.details`` so a warm cache loads already classified.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from pcassistant.core import app_classify as ac
from pcassistant.core.app_classify import (
    Classification,
    annotate,
    classify,
    is_uncertain,
    read,
)
from pcassistant.plugins.app_index import AppEntry, AppIndex

FIXTURE = Path(__file__).parent / "fixtures" / "exe_labels.json"


def _rows() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _predict(row: dict) -> Classification:
    return classify(row["name"], row["target"], surface=row["surface"])


def test_rules_label_the_fixture_at_target_quality():
    rows = _rows()
    assert len(rows) >= 40
    tp = fp = fn = tn = 0
    wrong: list[str] = []
    for row in rows:
        got = _predict(row).kind
        want = row["label"]
        if want == "app":
            if got == "app":
                tp += 1
            else:
                fn += 1
                wrong.append(f"{row['name']}: want app, got {got}")
        else:
            if got == "app":
                fp += 1
                wrong.append(f"{row['name']}: want {want}, got app")
            else:
                tn += 1
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    detail = (f"tp={tp} fp={fp} fn={fn} tn={tn} precision={precision:.3f} "
              f"recall={recall:.3f} wrong={wrong}")
    assert precision >= 0.95, detail
    assert recall >= 0.90, detail


def test_helper_updater_and_uninstaller_are_not_apps():
    rows = {r["name"]: r for r in _rows()}
    for name in ("Updater for Slack", "unins000", "vcredist_x64", "Crashpad Handler"):
        got = _predict(rows[name])
        assert got.kind == "helper", (name, got)
        assert got.confidence >= 0.75
        assert got.source == "rule"


def test_system32_unknown_is_system_but_curated_tools_are_apps():
    unknown = classify("Unknown Windows Binary", r"C:\Windows\System32\unknown.exe",
                       {"Surface": "app_paths"})
    assert unknown.kind == "system" and unknown.reason == "system-path"
    for stem, name in (("calc.exe", "Calculator"), ("cmd.exe", "Command Prompt"),
                       ("notepad.exe", "Notepad"), ("explorer.exe", "File Explorer")):
        got = classify(name, rf"C:\Windows\System32\{stem}", {"Surface": "app_paths"})
        assert got.kind == "app", (name, got)


def test_unclassified_exe_is_low_confidence_and_uncertain():
    got = classify("weird-tool", r"C:\Tools\weird-tool.exe")
    assert got.kind == "app"
    assert got.reason == "unclassified-exe"
    assert got.confidence == 0.60
    assert is_uncertain(got)
    assert not is_uncertain(Classification("app", 0.90, "rule", "installed-exe"))


def test_store_package_and_start_menu_shortcut_are_apps():
    uwp = classify("Photos", r"shell:AppsFolder\Microsoft.Windows.Photos_8wekyb3d8bbwe!App")
    assert uwp.kind == "app" and uwp.reason == "uwp" and uwp.confidence == 0.98
    sm = classify("Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  {"Surface": "start_menu"})
    assert sm.kind == "app" and sm.reason == "start-menu"


def test_non_exe_target_is_document():
    got = classify("User Guide", r"C:\Program Files\Everything\readme.chm",
                   {"Surface": "start_menu"})
    assert got.kind == "document" and got.reason == "non-exe"
    assert got.confidence == 0.80


def test_annotate_roundtrips_through_details_and_survives_cache():
    c = Classification("helper", 0.9, "rule", "helper-name")
    details: dict = {}
    annotate(details, c)
    assert set(details) == {"class", "class_source", "class_confidence", "class_reason"}
    json.dumps(details)  # every value is JSON-serialisable
    back = read(details)
    assert back == c
    assert read({}) is None
    assert read({"class": "bogus"}) is None


def test_infer_surface_for_legacy_cache_entry():
    details = {"Target": r"C:\Windows\explorer.exe", "TargetChecked": True,
               "Path": r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\File Explorer.lnk"}
    got = classify("File Explorer", details["Target"], details)
    assert got.kind == "app" and got.reason in ("start-menu", "system-tool")


def test_refresh_persists_classification(tmp_path):
    cache = tmp_path / "apps_cache.json"
    exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    scanner = lambda: [AppEntry("Chrome", exe, "Application",
                                {"Path": exe, "Target": exe, "Surface": "start_menu"})]
    idx = AppIndex(cache, [scanner])
    assert idx.refresh() == 1
    written = json.loads(cache.read_text(encoding="utf-8"))
    det = written["entries"][0]["details"]
    assert det["class"] == "app"
    assert det["class_source"] == "rule"
    assert "Surface" in det

    def boom(*_a, **_k):
        raise AssertionError("classifier must not run when provenance is cached")

    reopened = AppIndex(cache, [], classifier=boom)
    (entry,) = reopened.entries()
    assert read(entry.details).kind == "app"


def test_scanners_tag_their_surface():
    from pcassistant.plugins import app_index
    import inspect
    src = inspect.getsource(app_index)
    assert '"Surface": "uwp"' in src or "'Surface': 'uwp'" in src
    assert '"Surface": "start_menu"' in src
    assert '"Surface": "app_paths"' in src
