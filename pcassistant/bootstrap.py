"""Wires the Qt-free core together."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .convert.currency import RateCache, default_fetch
from .core.browser_history import bookmarks as read_bookmarks, history as read_history
from .core.clipboard import ClipboardHistory
from .core.controller import ActivationController
from .core.frecency import boost_for
from .core.foldertools import run_tool
from .core.gemini import GeminiClient
from .core.launch_policy import LaunchPolicy
from .core.launcher import Backend, Launcher
from .core.notes import NoteStore
from .core.router import Router
from .core.settings import Settings, SettingsStore
from .core.snippets import snippets_from
from .core.state import StateStore
from .core.timers import TimerService
from .plugins.app_index import AppIndex
from .plugins.apps import AppLauncherPlugin, PinnedAppsPlugin, RecentAppsPlugin
from .plugins.ask_ai import AskAIPlugin
from .plugins.audio_control import AudioControlPlugin
from .plugins.browser_history import BrowserHistoryPlugin
from .plugins.calculator import CalculatorPlugin
from .plugins.clipboard import ClipboardPlugin
from .plugins.convert import ConvertPlugin
from .plugins.devtools import DevToolsPlugin
from .plugins.encoding import EncodingPlugin
from .plugins.features import FeaturesPlugin
from .plugins.digup_search import DigUpPlugin
from .plugins.file_search import FileSearchPlugin
from .plugins.folder_tools import FolderToolsPlugin
from .plugins.intents import IntentsPlugin
from .plugins.notes import NotesPlugin
from .plugins.process_killer import ProcessKillerPlugin
from .plugins.run_command import RunCommandPlugin
from .plugins.shell_ai import ShellAIPlugin
from .plugins.snippets import SnippetsPlugin
from .plugins.system_commands import SystemCommandsPlugin
from .plugins.system_monitor import SystemMonitorPlugin
from .plugins.timers import TimersPlugin
from .plugins.triggers import TriggersPlugin
from .plugins.web_search import WebSearchPlugin
from .plugins.window_switcher import WindowSwitcherPlugin
from .plugins.workspace import WorkspacePlugin


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = base / "PCAssistant"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class Services:
    router: Router
    controller: ActivationController
    state: StateStore
    index: AppIndex
    policy: LaunchPolicy
    launcher: Launcher
    settings: SettingsStore
    file_plugin: FileSearchPlugin
    rates: RateCache
    ai_opener: Callable | None = None
    timers: TimerService | None = None
    clipboard: ClipboardHistory | None = None
    notes: NoteStore | None = None
    workspace_plugin: WorkspacePlugin | None = None
    third_party: list = field(default_factory=list)      # the user's own plugins
    trash_dir: Path | None = None                        # deleted files wait here until undone or pruned

    def apply_settings(self) -> None:
        """Push the current settings into live objects (call after the settings dialog saves)."""
        self.policy.trusted_sources = frozenset(self.settings.value.trusted_sources)

    def ai_client(self) -> GeminiClient | None:
        s, key = self.settings.value, self.settings.api_key()
        if not s.ask_ai_enabled or not key:
            return None
        kw = {"opener": self.ai_opener} if self.ai_opener else {}
        return GeminiClient(key, s.gemini_model, **kw)


def build_services(*, directory: Path | None = None, backend: Backend | None = None, scanners: list | None = None,
                   known_folders: dict[str, str] | None = None, rates_fetch: Callable[[], dict] | None = None,
                   ai_opener: Callable | None = None, process_lister: Callable | None = None,
                   timer_service: TimerService | None = None,
                   tools: Callable[[str], tuple[bool, str]] | None = None) -> Services:
    d = directory or config_dir()
    settings = SettingsStore(d / "settings.json")
    state = StateStore(d / "state.json")
    index = AppIndex(d / "apps_cache.json", scanners,
                     model_labeler=_app_model_labeler(settings))
    rates = RateCache(d / "rates.json", rates_fetch or default_fetch)
    val = settings.value
    clipboard = ClipboardHistory(d / "clipboard.json",
                                 limit=val.clipboard_limit,
                                 sensitive=list(val.clipboard_sensitive),
                                 exclude=list(val.clipboard_exclude))
    file_plugin = FileSearchPlugin(lambda: settings.value, known_folders)
    from .core.processes import list_processes
    lister = process_lister or list_processes
    timers = timer_service or TimerService()
    notes = NoteStore(d / "notes.db", encrypt=settings.value.notes_encrypt, legacy_path=d / "notes.json")
    # The projects are found in the folders the user actually works in.
    project_roots = [v for v in (known_folders or {}).values() if v] + [os.path.expanduser("~")]
    workspace_plugin = WorkspacePlugin(project_roots)
    # Order matters: it is the home-view section order (Pinned, Recent, Suggestions).
    plugins = [PinnedAppsPlugin(state), RecentAppsPlugin(state), AppLauncherPlugin(index, state),
               TriggersPlugin(lambda: settings.value.trigger_patterns, index),
               FeaturesPlugin(),
               ClipboardPlugin(clipboard), SystemCommandsPlugin(), SystemMonitorPlugin(), ProcessKillerPlugin(lister),
               ConvertPlugin(rates, home_currency=lambda: settings.value.home_currency), CalculatorPlugin(),
               file_plugin, DigUpPlugin(lambda: settings.value), FolderToolsPlugin(), TimersPlugin(timers),
               IntentsPlugin(),
    DevToolsPlugin(),
               SnippetsPlugin(lambda: snippets_from(settings.value.snippets)),
               RunCommandPlugin(), NotesPlugin(notes),
               AskAIPlugin(lambda: settings.value, lambda: bool(settings.api_key())), WebSearchPlugin(),
               WindowSwitcherPlugin(), AudioControlPlugin(), workspace_plugin,
               EncodingPlugin(), BrowserHistoryPlugin(),
               ShellAIPlugin(lambda: services.ai_client())]
    policy = LaunchPolicy(frozenset(settings.value.trusted_sources))
    launcher = Launcher(backend)
    controller = ActivationController(policy=policy, launcher=launcher, state=state, timers=timers,
                                      tools=tools or run_tool)
    frecency = lambda rid: boost_for(state.uses(rid))
    services = Services(Router(plugins, frecency=frecency), controller, state, index, policy, launcher, settings, file_plugin, rates,
                        ai_opener, timers, clipboard, notes, workspace_plugin, trash_dir=d / "trash")
    _load_third_party(services)
    return services


def _app_model_labeler(settings: SettingsStore):
    """Build the optional app-classification labeler only when a Gemini key exists."""
    if not settings.api_key():
        return None

    def label(batch: list[dict]) -> list[dict]:
        from .core.gemini import GeminiClient
        client = GeminiClient(settings.api_key(), settings.value.gemini_model)
        prompt = (
            "Classify each Windows launcher entry as one of: app, document, helper, system. "
            "app = user-facing launchable application; document = shortcut that opens a file; "
            "helper = updater, installer, uninstaller, crash handler or telemetry; "
            "system = OS binary or background service. "
            'Return ONLY a JSON array of objects: [{"id": "...", "kind": "...", "confidence": 0.0}].\n'
            + json.dumps(batch, ensure_ascii=False)
        )
        raw = client.generate(prompt, "ask").strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:].lstrip()
        return json.loads(raw)

    return label


def _load_third_party(services: Services) -> None:
    """Add the user's own plugins to the router."""
    try:
        from .core.plugin_loader import reload_all
        third_party, _errors = reload_all()
    except Exception:
        third_party = []
    if third_party:
        services.router.plugins.extend(third_party)
        services.third_party = third_party
