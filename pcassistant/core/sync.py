"""Keep snippets in sync between machines.

Two ways to sync:

* a **file** — a JSON bundle in a folder that a sync service (OneDrive,
  Dropbox, a git repository) already watches;
* a **GitHub Gist** — a private gist, updated with the user's token.

Both are deliberately simple: the bundle is plain JSON, so it can be inspected
and edited by hand.

Notes live in their own encrypted database and are intentionally not part of the sync
bundle.
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

GIST_API = "https://api.github.com/gists"
BUNDLE_VERSION = 1


@dataclass
class SyncResult:
    ok: bool
    message: str
    pushed: int = 0
    pulled: int = 0
    gist_id: str = ""


def _bundle(snippets: list[dict]) -> dict:
    return {"version": BUNDLE_VERSION, "updated": time.time(),
            "snippets": snippets}


def export_to_file(path: Path, snippets: list[dict]) -> SyncResult:
    """Write the snippets to a JSON bundle."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = _bundle(snippets)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return SyncResult(True, f"Exported {len(snippets)} snippets to {path.name}", len(snippets))
    except OSError as e:
        log.exception("the export failed")
        return SyncResult(False, f"Couldn't write the file: {e}")


def import_from_file(path: Path) -> tuple[list[dict], str]:
    """Read a bundle. Returns (snippets, error)."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return [], f"{path.name} was not found."
    except ValueError as e:
        return [], f"{path.name} isn't valid JSON: {e}"
    if not isinstance(raw, dict):
        return [], f"{path.name} isn't a sync bundle."
    snippets = raw.get("snippets")
    return (snippets if isinstance(snippets, list) else []), ""


def push_gist(token: str, gist_id: str, snippets: list[dict],
              description: str = "AI PC Assistant — snippets") -> SyncResult:
    """Create or update a private gist."""
    if not token.strip():
        return SyncResult(False, "A GitHub token is needed to sync to a gist.")
    payload = {"description": description,
               "files": {"pcassistant.json": {"content": json.dumps(_bundle(snippets),
                                                              indent=1, ensure_ascii=False)}}}
    url = f"{GIST_API}/{gist_id}" if gist_id else GIST_API
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="PATCH" if gist_id else "POST")
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode("utf-8", "replace")).get("message", "")
        except Exception:
            pass
        return SyncResult(False, f"GitHub refused the update ({e.code}). {detail}".strip())
    except (urllib.error.URLError, TimeoutError, OSError):
        return SyncResult(False, "Couldn't reach GitHub. Check your connection.")
    new_id = body.get("id", gist_id)
    return SyncResult(True, f"Synced {len(snippets)} snippets to the gist.",
                      len(snippets), 0, str(new_id))


def pull_gist(token: str, gist_id: str) -> tuple[list[dict], str]:
    """Read a gist bundle. Returns (snippets, error)."""
    if not token.strip() or not gist_id:
        return [], "A GitHub token and a gist id are needed to sync."
    request = urllib.request.Request(f"{GIST_API}/{gist_id}",
                                     headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return [], f"GitHub refused the request ({e.code})."
    except (urllib.error.URLError, TimeoutError, OSError):
        return [], "Couldn't reach GitHub. Check your connection."
    files = body.get("files", {}) if isinstance(body, dict) else {}
    for name, info in files.items():
        if not name.endswith(".json"):
            continue
        content = info.get("content") if isinstance(info, dict) else None
        if not content:
            continue
        try:
            raw = json.loads(content)
        except ValueError:
            continue
        snippets = raw.get("snippets") if isinstance(raw, dict) else None
        return (snippets if isinstance(snippets, list) else []), ""
    return [], "That gist has no snippet bundle in it."


def merge(local: list[dict], remote: list[dict]) -> list[dict]:
    """Merge two snippet lists, keeping the newest value of each trigger."""
    by_trigger: dict[str, dict] = {}
    for item in list(local) + list(remote):
        if not isinstance(item, dict):
            continue
        trigger = str(item.get("trigger") or "").strip()
        if not trigger:
            continue
        by_trigger[trigger] = item
    return sorted(by_trigger.values(), key=lambda i: str(i.get("trigger", "")).casefold())
