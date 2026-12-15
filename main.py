"""Start the AI PC Assistant.

Run it from this folder with any Python 3.11+:

    python main.py

If that Python does not have PySide6, the project's own virtual environment (``.venv``) is
used automatically, so the command works even with a bare system Python.
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

_GUARD = "PCASSISTANT_BOOTSTRAPPED"


def _venv_python() -> Path | None:
    """The project's virtual environment, if it has one."""
    for folder in (".venv", "venv"):
        base = HERE / folder / "Scripts"
        for exe in ("python.exe", "pythonw.exe"):
            candidate = base / exe
            if candidate.exists():
                return candidate
    return None


def _has_qt() -> bool:
    try:
        import PySide6  # noqa: F401
    except Exception:
        return False
    return True


def main() -> int:
    if not _has_qt():
        if os.environ.get(_GUARD):
            print("PySide6 is missing. Install it with:  pip install PySide6 tzdata")
            return 1
        venv = _venv_python()
        if venv is None:
            print("PySide6 is missing and there is no .venv in this folder.\n"
                  "Create one with:  python -m venv .venv\n"
                  "Then install:      .venv\\Scripts\\pip install PySide6 tzdata")
            return 1
        env = dict(os.environ, **{_GUARD: "1"})
        return subprocess.call([str(venv), str(HERE / "main.py"), *sys.argv[1:]], env=env)

    from pcassistant.app import main as run
    return run()


if __name__ == "__main__":
    sys.exit(main())
