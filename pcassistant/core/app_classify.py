"""Deterministic classification of app-index entries.

Pure (no Qt, no I/O): every rule reads only the entry's name, target and surface.
Classification is provenance: the rule result is cached in ``AppEntry.details`` as
``class`` / ``class_source`` / ``class_confidence`` / ``class_reason`` so a warm
cache loads without touching the network or a model.

Kinds:
  app       user-facing launchable application
  document  file opened in an app (help file, .pdf shortcut, ...)
  helper    updater/installer/uninstaller/telemetry/crash helper
  system    OS binary or background service that is not a user app
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Callable, Mapping

log = logging.getLogger(__name__)

KINDS = ("app", "document", "helper", "system")
UNCERTAIN_BELOW = 0.75

ModelLabeler = Callable[[list[dict]], list[dict]]

# Token/word-level helper markers: slack-updater, GoogleUpdate, unins000, vcredist_x64,
# crashpad_handler, NvTelemetryContainer, print spool service...
_HELPER = re.compile(
    r"(?i)(?:^|[^a-z0-9])(?:unins\w*|setup|install(?:er)?|update[r]?|update|crash\w*|"
    r"dxsetup|vcredist\w*|vc_redist\w*|helper|service|report(?:er)?|telemetry|elevation|"
    r"elevate)"
)
# ...and the same markers inside concatenated names (GoogleUpdate, SlackUpdater).
_HELPER_INLINE = re.compile(
    r"(?i)(?:unins\d*|setup|installer|updater|update|crashpad|crashhandler|crashreporter|"
    r"telemetry|vcredist|vc_redist|dxsetup|helper|elevation)"
)

SYSTEM_KEEP = frozenset({
    "cmd", "powershell", "pwsh", "notepad", "mspaint", "calc", "taskmgr",
    "regedit", "control", "explorer", "wt",
})

_SYSTEM_DIRS = (
    r"\program files\windows defender\\",
    r"\program files\windowsapps\\",
    r"\program files (x86)\windows defender\\",
    r"\program files (x86)\windowsapps\\",
)


@dataclass(frozen=True)
class Classification:
    kind: str
    confidence: float
    source: str
    reason: str


def _stem(path_or_name: str) -> str:
    base = os.path.basename((path_or_name or "").replace("/", "\\").strip().rstrip("\\"))
    stem, ext = os.path.splitext(base)
    return stem if ext.lower() in (".exe", ".lnk", ".com", ".bat", ".cmd") else base


def _norm(path: str) -> str:
    return os.path.expandvars((path or "").strip().strip('"')).replace("/", "\\").casefold()


def _under(path: str, root: str) -> bool:
    p, r = _norm(path), _norm(root).rstrip("\\")
    return bool(r) and (p == r or p.startswith(r + "\\"))


def _env(name: str) -> str:
    return os.path.expandvars(os.environ.get(name, ""))


def _is_helper(stem: str) -> bool:
    return bool(_HELPER.search(stem) or _HELPER_INLINE.search(stem))


def classify(name: str, target: str, details: Mapping[str, str] | None = None,
             *, surface: str = "") -> Classification:
    """Classify one index entry. The first matching rule wins; a rule is pure."""
    det = details or {}
    surface = surface or str(det.get("Surface", "") or "")
    raw_target = str(target or "").strip()
    low_target = raw_target.replace("/", "\\").casefold()
    ext = os.path.splitext(low_target)[1]

    # 1. Store / MSIX package.
    if surface == "uwp" or low_target.startswith("shell:appsfolder\\"):
        return Classification("app", 0.98, "rule", "uwp")

    # 2. Helpers by their binary or shortcut name.
    helper_stem = _stem(raw_target) if raw_target else ""
    if helper_stem and _is_helper(helper_stem):
        return Classification("helper", 0.90, "rule", "helper-name")
    if name and _is_helper(str(name)):
        return Classification("helper", 0.90, "rule", "helper-name")

    # 3. Non-executable target (a .chm, .pdf, .url shortcut) is a document.
    if raw_target and not low_target.startswith("shell:") and ext not in ("", ".exe", ".lnk"):
        return Classification("document", 0.80, "rule", "non-exe")

    # 4. A Start Menu shortcut (with or without a resolved .exe) is a user app.
    if surface == "start_menu":
        return Classification("app", 0.92, "rule", "start-menu")

    # 5. Windows system binaries. Curated tools are apps; the rest are system.
    if low_target.endswith(".exe") and _under(raw_target, _env("SystemRoot") or r"C:\Windows"):
        stem = _stem(raw_target).casefold()
        if stem in SYSTEM_KEEP:
            return Classification("app", 0.88, "rule", "system-tool")
        return Classification("system", 0.90, "rule", "system-path")

    # 6. System app directories that live under Program Files.
    norm = _norm(raw_target)
    if any(part in norm for part in _SYSTEM_DIRS):
        return Classification("system", 0.88, "rule", "system-dir")

    # 7. Installed program directories.
    if low_target.endswith(".exe"):
        roots = (
            _env("ProgramFiles") or r"C:\Program Files",
            _env("ProgramFiles(x86)") or r"C:\Program Files (x86)",
            os.path.join(_env("LOCALAPPDATA"), "Programs"),
        )
        if any(_under(raw_target, r) for r in roots if r):
            return Classification("app", 0.88, "rule", "installed-exe")

    # 8. Missing target or a bare shell/lnk entry: still a document-ish row, not an app.
    if not low_target.endswith(".exe"):
        return Classification("document", 0.80, "rule", "non-exe")

    # 9. An .exe elsewhere: keep it launchable but flag it as uncertain.
    return Classification("app", 0.60, "rule", "unclassified-exe")


def annotate(details: dict, c: Classification) -> None:
    """Write provenance into an entry's details dict (plain JSON-serialisable values)."""
    details["class"] = c.kind
    details["class_source"] = c.source
    details["class_confidence"] = float(c.confidence)
    details["class_reason"] = c.reason


def read(details: Mapping[str, str] | None) -> Classification | None:
    """Read cached provenance, or None when the entry has never been classified."""
    det = details or {}
    kind = det.get("class")
    if kind not in KINDS:
        return None
    try:
        confidence = float(det.get("class_confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    return Classification(
        kind=str(kind),
        confidence=max(0.0, min(1.0, confidence)),
        source=str(det.get("class_source") or "rule"),
        reason=str(det.get("class_reason") or ""),
    )


def is_uncertain(c: Classification) -> bool:
    return c.confidence < UNCERTAIN_BELOW


def visible(cls: str | None, query: str, name: str) -> bool:
    """Whether an app entry belongs in fuzzy results for `query`.

    Helpers and system binaries stay hidden from fuzzy searching, but typing the exact
    name (or the exact stem) still finds them — an escape hatch, never a deletion.
    """
    if cls not in ("helper", "system"):
        return True
    q = (query or "").strip().casefold()
    if not q:
        return False
    n = (name or "").strip().casefold()
    return q == n or q == os.path.splitext(n)[0]


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def apply_model_labels(entries: list, labeler: ModelLabeler) -> int:
    """Ask the model only about entries the rules left uncertain.

    Request item: ``{"id", "name", "target", "surface"}``.
    Response item: ``{"id", "kind", "confidence"}``.
    Invalid, duplicate or unknown records are ignored; labeler failures are logged
    and swallowed so the deterministic verdict always survives. Returns how many
    labels were applied.
    """
    pending: list = []
    request: list[dict] = []
    for i, e in enumerate(entries):
        c = read(getattr(e, "details", None))
        if c is None or not is_uncertain(c) or c.source == "model":
            continue
        det = e.details or {}
        target = str(det.get("Target") or e.target or "")
        surface = str(det.get("Surface", "") or "")
        item_id = str(i)
        pending.append((item_id, e))
        request.append({"id": item_id, "name": e.name, "target": target, "surface": surface})
    if not request:
        return 0
    try:
        response = labeler(request)
    except Exception:
        log.exception("app classification model labeler failed")
        return 0
    if not isinstance(response, list):
        log.warning("app classification model returned %s, expected a list", type(response).__name__)
        return 0
    by_id = dict(pending)
    applied: set[str] = set()
    count = 0
    for rec in response:
        if not isinstance(rec, dict):
            continue
        rid = str(rec.get("id", ""))
        if rid not in by_id or rid in applied:
            continue
        kind = rec.get("kind")
        confidence = rec.get("confidence")
        if kind not in KINDS or not _is_number(confidence):
            continue
        confidence = float(confidence)
        if not (0.0 <= confidence <= 1.0) or confidence < UNCERTAIN_BELOW:
            continue
        entry = by_id[rid]
        annotate(entry.details, Classification(str(kind), confidence, "model", "model"))
        applied.add(rid)
        count += 1
    return count
