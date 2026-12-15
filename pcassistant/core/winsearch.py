"""Windows Search (WSearch) client: query the same SYSTEMINDEX the Windows 11 search flyout reads.

The index is published through the OLE DB provider ``Search.CollatorDSO`` ("Application=Windows").
Nothing in the venv can speak OLE DB, so the provider is driven from one short-lived PowerShell
process that opens an ADODB connection and prints the rows as JSON.  The process is started hidden
and dies immediately, so there is no resident COM object and no console flash.

Every string that reaches the SELECT is built by :func:`sql_for`, and the PowerShell script receives
it base64-encoded, so no quoting rule is left to the caller.  Parsing is separate and pure, which is
what the tests exercise: they never touch a real index.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime

log = logging.getLogger(__name__)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POWERSHELL = "powershell.exe"
PROVIDER = 'Provider=Search.CollatorDSO;Extended Properties="Application=Windows";'
TIMEOUT = 6.0                    # a cold WSearch picks up in ~200 ms; 6 s covers a busy index
MAX_WORDS = 4                    # more LIKE terms only make the plan slower, never the result better
MAX_LIMIT = 50


class WindowsSearchError(RuntimeError):
    pass


@dataclass(frozen=True)
class Hit:
    name: str
    path: str
    size: int = 0
    modified: float = 0.0        # epoch seconds, 0.0 when the row carries no date
    kind: str = ""               # the shell's type text, e.g. "PDF Document"


def available() -> bool:
    """Windows Search only exists on Windows; everywhere else every call is a cheap no-op."""
    return sys.platform == "win32"


# ------------------------------------------------------------------ query building
def sql_for(text: str, limit: int = 8) -> str:
    """The ADO query for `text`.

    Each word is matched against the display name and the whole phrase against the indexed
    contents (FREETEXT), which is how the Start menu finds a file by something inside it.
    ``%`` and ``_`` are left alone: they are LIKE wildcards, and treating them as literal
    text would break searches such as "100%".
    """
    words = [w for w in (text or "").split() if w][:MAX_WORDS]
    n = max(1, min(int(limit), MAX_LIMIT))
    if not words:
        return f"SELECT TOP {n} System.ItemNameDisplay FROM SYSTEMINDEX WHERE 0=1"
    like = " OR ".join("System.ItemNameDisplay LIKE '%{}%'".format(w.replace("'", "''")) for w in words)
    phrase = " ".join(words).replace('"', " ").replace("'", "''")
    return ("SELECT TOP {n} System.ItemNameDisplay, System.ItemPathDisplay, System.Size, "
            "System.DateModified, System.ItemTypeText FROM SYSTEMINDEX "
            "WHERE ({like} OR FREETEXT(System.Search.Contents, '\"{phrase}\"')) "
            "AND NOT System.ItemPathDisplay LIKE '%$Recycle.Bin%' "
            "ORDER BY System.DateModified DESC").format(n=n, like=like, phrase=phrase)


# The provider gets the SQL as base64 so its quotes can never close this single-quoted literal.
_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
function Fmt($v) {
  if ($v -is [datetime]) { return $v.ToUniversalTime().ToString('o') }
  if ($null -eq $v) { return '' }
  return [string]$v
}
$sql = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__SQL64__'))
$conn = New-Object -ComObject ADODB.Connection
$opened = $false
try {
  $conn.Open('__PROVIDER__')
  $opened = $true
  $rs = $conn.Execute($sql)
  $rows = @()
  while (-not $rs.EOF) {
    $rows += [pscustomobject]@{
      n = Fmt $rs.Fields.Item(0).Value
      p = Fmt $rs.Fields.Item(1).Value
      s = Fmt $rs.Fields.Item(2).Value
      m = Fmt $rs.Fields.Item(3).Value
      t = Fmt $rs.Fields.Item(4).Value
    }
    $rs.MoveNext()
  }
  $rs.Close()
  ConvertTo-Json -InputObject @($rows) -Compress -Depth 2
} finally {
  if ($opened) { $conn.Close() }
}
"""


def ps_script(sql: str) -> str:
    """The PowerShell source for one query (pure, so the wiring can be inspected in a test)."""
    return (_PS_SCRIPT.replace("__SQL64__", base64.b64encode(sql.encode("utf-8")).decode("ascii"))
            .replace("__PROVIDER__", PROVIDER))


def _run(script: str, timeout: float) -> str:
    """Run PowerShell hidden and return its stdout; raise WindowsSearchError when it failed."""
    cmd = [POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand",
           base64.b64encode(script.encode("utf-16-le")).decode("ascii")]
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    out = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode != 0 or not out:
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise WindowsSearchError(err[-1] if err else f"powershell exited {proc.returncode}")
    return out


# ------------------------------------------------------------------ parsing
def _as_int(value) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _as_time(value) -> float:
    text = str(value or "").strip()
    if not text:
        return 0.0
    text = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0.0


def parse_rows(payload: str) -> list[Hit]:
    """Turn the provider's JSON into hits. `ConvertTo-Json` emits an object for a single row."""
    payload = (payload or "").strip()
    if not payload or payload == "null":
        return []
    try:
        rows = json.loads(payload)
    except ValueError:
        log.debug("Windows Search returned non-JSON output")
        return []
    if isinstance(rows, dict):
        rows = [rows]
    hits: list[Hit] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        path = str(row.get("p") or "")
        name = str(row.get("n") or "") or os.path.basename(path)
        if not path or not name:
            continue
        hits.append(Hit(name=name, path=path, size=_as_int(row.get("s")),
                        modified=_as_time(row.get("m")), kind=str(row.get("t") or "")))
    return hits


_STATE = re.compile(r"STATE\s*:\s*\d+\s+([A-Z_]+)")


def parse_sc_state(text: str) -> str:
    """The service state out of `sc.exe query WSearch` ("RUNNING", "STOPPED", ...), or ""."""
    found = _STATE.search(text or "")
    return found.group(1) if found else ""


def service_state(timeout: float = 3.0) -> str:
    """Ask the service manager directly. Empty when WSearch is not installed or the call failed."""
    if not available():
        return ""
    try:
        proc = subprocess.run(["sc.exe", "query", "WSearch"], capture_output=True,
                              timeout=timeout, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.debug("sc.exe query failed: %s", exc)
        return ""
    return parse_sc_state(proc.stdout.decode("utf-8", "replace"))


# ------------------------------------------------------------------ client
def search(text: str, limit: int = 8, timeout: float = TIMEOUT) -> list[Hit]:
    """Indexed hits for `text`, newest first. Any failure is an empty result, never an exception."""
    if not available() or not (text or "").strip():
        return []
    try:
        return parse_rows(_run(ps_script(sql_for(text, limit)), timeout))
    except (OSError, subprocess.TimeoutExpired, WindowsSearchError) as exc:
        log.debug("Windows Search query failed: %s", exc)
        return []


def ping(timeout: float = 3.0) -> bool:
    """True when the index answers at all (the service is up and SYSTEMINDEX is readable)."""
    if not available():
        return False
    probe = ("SELECT TOP 1 System.ItemNameDisplay, System.ItemPathDisplay, System.Size, "
             "System.DateModified, System.ItemTypeText FROM SYSTEMINDEX")
    try:
        _run(ps_script(probe), timeout)
    except (OSError, subprocess.TimeoutExpired, WindowsSearchError):
        return False
    return True
