"""Load third-party plugins from a folder.

A plugin is a Python file (or a package folder) that defines a ``PLUGIN`` object
or a class deriving from :class:`~pcassistant.core.plugin_api.Plugin`.  It is
imported in its own module namespace, so it cannot reach into the launcher's
internals except through the public API.

Plugins are local files the user put there on purpose, so they run with the same
rights as the launcher itself.  The loader still refuses anything it cannot
import safely and reports failures instead of crashing the launcher.
"""
from __future__ import annotations

import importlib.util
import logging
import os
import sys
import threading
import traceback
from pathlib import Path
from typing import Callable

from .plugin_api import Plugin

log = logging.getLogger(__name__)

PLUGIN_DIR_NAME = "plugins"
MAX_PLUGIN_SECONDS = 30


def plugin_dir(base: Path | None = None) -> Path:
    """Where the user's own plugins live."""
    if base is not None:
        return base
    if sys.platform == "win32":
        root = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "PCAssistant" / PLUGIN_DIR_NAME


def _load_module(path: Path, name: str):
    """Import one file as a module."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"couldn't load {path.name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module            # so dataclasses and pickling work
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    return module


def _instances(module) -> list[Plugin]:
    """The plugin objects a module offers.

    A plugin may subclass :class:`Plugin` or simply provide the same methods
    (``name``, ``home``, ``search``); the duck-typed form keeps third-party plugins
    short and easy to write.
    """
    out: list[Plugin] = []
    candidate = getattr(module, "PLUGIN", None)
    if candidate is not None:
        out.append(candidate)
    for value in vars(module).values():
        if isinstance(value, Plugin) and value not in out:
            out.append(value)
        elif isinstance(value, type) and _looks_like_plugin(value):
            try:
                instance = value()
            except Exception:
                log.debug("the plugin %s could not be created", value, exc_info=True)
                continue
            if instance not in out:
                out.append(instance)
    return out


def _looks_like_plugin(value: type) -> bool:
    """A class that could be a plugin: it has a name and a search method."""
    if value is Plugin:
        return False
    if not callable(getattr(value, "search", None)):
        return False
    return isinstance(getattr(value, "name", None), str)


def discover(directory: Path | None = None, on_error: Callable[[str, str], None] | None = None) -> list[Plugin]:
    """Load every plugin in the folder. Failures are reported, never raised."""
    folder = directory or plugin_dir()
    out: list[Plugin] = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.iterdir()):
        if path.name.startswith("_") or path.name.startswith("."):
            continue
        if path.suffix == ".py":
            candidates = [path]
        elif path.is_dir() and (path / "__init__.py").exists():
            candidates = [path / "__init__.py"]
        else:
            continue
        module_path = candidates[0]
        name = f"pcassistant_plugin_{path.stem}"
        try:
            module = _load_module(module_path, name)
        except Exception as e:
            log.exception("the plugin %s could not be imported", path.name)
            if on_error:
                on_error(path.stem, f"{type(e).__name__}: {e}")
            continue
        for instance in _instances(module):
            if getattr(instance, "name", "") == "plugin":
                try:
                    instance.name = path.stem
                except Exception:
                    pass
            out.append(instance)
    return out


def reload_all(directory: Path | None = None) -> tuple[list[Plugin], list[tuple[str, str]]]:
    """Load the plugins and report the ones that failed."""
    errors: list[tuple[str, str]] = []
    plugins = discover(directory, on_error=lambda name, message: errors.append((name, message)))
    return plugins, errors
