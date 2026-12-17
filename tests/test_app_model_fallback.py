"""Model fallback: labels only the entries deterministic rules leave uncertain."""
from __future__ import annotations

import json
import threading

from pcassistant.core.app_classify import (
    Classification,
    annotate,
    apply_model_labels,
    read,
)
from pcassistant.plugins.app_index import AppEntry, AppIndex


def _classified(name: str, target: str, kind: str, confidence: float,
                source: str = "rule") -> AppEntry:
    det = {"Target": target, "Surface": "start_menu"}
    annotate(det, Classification(kind, confidence, source, "rule-reason"))
    return AppEntry(name, target, "Application", det)


def _uncertain(name: str = "weird-tool", target: str = r"C:\Tools\weird-tool.exe") -> AppEntry:
    return _classified(name, target, "app", 0.60)


def test_model_is_not_called_when_rules_are_confident():
    entries = [
        _classified("Chrome", r"C:\Program Files\Google\Chrome\chrome.exe", "app", 0.92),
        _classified("Updater for Slack", r"C:\Program Files\Slack\slack-updater.exe", "helper", 0.90),
    ]

    def labeler(_batch):
        raise AssertionError("model must not be called when every entry is confident")

    assert apply_model_labels(entries, labeler) == 0


def test_model_receives_only_uncertain_entries():
    entries = [
        _classified("Chrome", r"C:\Program Files\Google\Chrome\chrome.exe", "app", 0.92),
        _classified("Updater for Slack", r"C:\Program Files\Slack\slack-updater.exe", "helper", 0.90),
        _uncertain(),
    ]
    seen: list[list[dict]] = []

    def labeler(batch):
        seen.append(batch)
        return [{"id": item["id"], "kind": "app", "confidence": 0.82} for item in batch]

    assert apply_model_labels(entries, labeler) == 1
    assert len(seen) == 1 and len(seen[0]) == 1
    item = seen[0][0]
    assert item["name"] == "weird-tool"
    assert {"id", "name", "target", "surface"} <= set(item)
    c = read(entries[-1].details)
    assert c.kind == "app" and c.source == "model" and c.confidence == 0.82


def test_invalid_model_labels_are_ignored():
    entries = [_uncertain("a"), _uncertain("b"), _uncertain("c"), _uncertain("d")]
    rule_before = [read(e.details) for e in entries]

    def labeler(batch):
        ids = [item["id"] for item in batch]
        return [
            {"id": ids[0], "kind": "bogus", "confidence": 0.9},       # bad kind
            {"id": ids[1], "kind": "helper", "confidence": 0.50},      # below threshold
            {"id": "9999", "kind": "helper", "confidence": 0.9},       # unknown id
            {"id": ids[2], "kind": "helper", "confidence": 1.50},      # out of range
        ]

    assert apply_model_labels(entries, labeler) == 0
    assert [read(e.details) for e in entries] == rule_before

    # Duplicate ids: only the first valid record is applied.
    calls = []

    def dup_labeler(batch):
        target = batch[0]
        calls.append(target["id"])
        return [
            {"id": target["id"], "kind": "helper", "confidence": 0.80},
            {"id": target["id"], "kind": "system", "confidence": 0.95},
        ]

    assert apply_model_labels(entries, dup_labeler) == 1
    assert read(entries[0].details).kind == "helper"


def test_model_label_is_marked_and_not_repeated():
    entry = _uncertain()
    first = lambda batch: [{"id": batch[0]["id"], "kind": "helper", "confidence": 0.85}]
    assert apply_model_labels([entry], first) == 1
    assert read(entry.details).source == "model"

    def second(_batch):
        raise AssertionError("a model-labelled entry must not be sent again")

    assert apply_model_labels([entry], second) == 0


def test_labeler_failure_keeps_rule_verdict_and_cache_written(tmp_path):
    cache = tmp_path / "apps_cache.json"
    exe = r"C:\Tools\weird-tool.exe"
    scanner = lambda: [AppEntry("weird-tool", exe, "Application", {"Target": exe})]

    def broken(_batch):
        raise RuntimeError("network down")

    idx = AppIndex(cache, [scanner], model_labeler=broken)
    done = threading.Event()
    idx.refresh_async(lambda _n: done.set())
    assert done.wait(5), "refresh_async did not finish"

    data = json.loads(cache.read_text(encoding="utf-8"))
    det = data["entries"][0]["details"]
    assert det["class"] == "app"
    assert det["class_source"] == "rule"
    assert det["class_confidence"] == 0.60
    (entry,) = idx.entries()
    assert read(entry.details).source == "rule"


def test_refresh_async_applies_model_and_rewrites_cache(tmp_path):
    cache = tmp_path / "apps_cache.json"
    exe = r"C:\Tools\weird-tool.exe"
    scanner = lambda: [AppEntry("weird-tool", exe, "Application", {"Target": exe})]
    seen = []

    def labeler(batch):
        seen.append(batch)
        return [{"id": b["id"], "kind": "helper", "confidence": 0.88} for b in batch]

    idx = AppIndex(cache, [scanner], model_labeler=labeler)
    done = threading.Event()
    idx.refresh_async(lambda _n: done.set())
    assert done.wait(5)

    data = json.loads(cache.read_text(encoding="utf-8"))
    det = data["entries"][0]["details"]
    assert det["class"] == "helper" and det["class_source"] == "model"
    assert len(seen) == 1


def test_no_labeler_is_offline_safe(tmp_path):
    cache = tmp_path / "apps_cache.json"
    exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    scanner = lambda: [AppEntry("Chrome", exe, "Application",
                                {"Target": exe, "Surface": "start_menu"})]
    idx = AppIndex(cache, [scanner])
    assert idx._model_labeler is None
    done = threading.Event()
    idx.refresh_async(lambda _n: done.set())
    assert done.wait(5)
    (entry,) = idx.entries()
    assert read(entry.details).source == "rule"
    assert cache.exists()
