"""System dashboard rows: CPU, memory, disk, battery, uptime, network, processes."""
from __future__ import annotations

from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.sysstats import human_bytes, human_uptime, snapshot

TRIGGERS = ("system", "stat", "dashboard", "cpu", "memory", "ram", "battery", "disk", "storage",
            "performance", "uptime", "network", "resources", "status")


class SystemMonitorPlugin(Plugin):
    """Typing "system", "cpu", "memory" ... shows a compact live dashboard as rows.

    Everything is best-effort: a field the OS won't give us is simply omitted.
    """

    name = "system_monitor"

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = query.strip().casefold()
        if len(q) < 2:
            return []
        if not any(q == t or q in t or t in q for t in TRIGGERS):
            return []
        s = snapshot()
        rows: list[Result] = []

        def add(key: str, title: str, subtitle: str, glyph: str):
            rows.append(Result(title=title, subtitle=subtitle, kind=Kind.INFO, action=ActionType.NOTHING,
                               target=f"stat:{key}", badge="", score=150.0 - len(rows), section="System",
                               details={"glyph": glyph}))

        if s.cpu_percent is not None:
            add("cpu", f"CPU  {s.cpu_percent:.0f}%", f"{s.cpu_count} logical core{'s' if s.cpu_count != 1 else ''}", "chart")
        if s.mem_total:
            pct = (s.mem_used or 0) * 100 / s.mem_total
            add("memory", f"Memory  {human_bytes(s.mem_used)} of {human_bytes(s.mem_total)}",
                f"{pct:.0f}% in use", "memory")
        if s.disk_total:
            free = s.disk_total - (s.disk_used or 0)
            add("disk", f"Disk {s.disk_root}  {human_bytes(free)} free",
                f"{human_bytes(s.disk_used)} used of {human_bytes(s.disk_total)}", "disk")
        if s.battery_percent is not None:
            add("battery", f"Battery  {s.battery_percent}%",
                "Plugged in" if s.battery_plugged else "Running on battery", "battery")
        if s.uptime_seconds is not None:
            add("uptime", f"Uptime  {human_uptime(s.uptime_seconds)}", "Since the last restart", "clock")
        if s.net_recv is not None:
            add("network", f"Network  {human_bytes(s.net_recv)} received",
                f"{human_bytes(s.net_sent)} sent this session", "network")
        if s.processes:
            add("processes", f"{s.processes} processes", "Currently running", "list")
        return rows
