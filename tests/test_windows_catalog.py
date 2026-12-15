"""The Windows catalogue: settings deep links and admin consoles, honest and safe."""
from pcassistant.core.intents import INTENTS, IntentSpec, intent_result, match_intents
from pcassistant.core.launch_policy import LaunchPolicy, Verdict
from pcassistant.core.models import ActionType, Kind, Result


def test_no_duplicate_ids():
    ids = [s.id for s in INTENTS]
    assert len(ids) == len(set(ids))


def test_every_settings_row_uses_ms_settings():
    for spec in INTENTS:
        if spec.action is ActionType.OPEN_URI:
            assert spec.target.lower().startswith("ms-settings:"), spec.id


def test_every_admin_tool_points_at_system32():
    for spec in INTENTS:
        if spec.action is ActionType.LAUNCH:
            assert spec.target.lower().endswith((".msc", ".exe")), spec.id
            assert "system32" in spec.target.lower(), spec.id


def test_core_pages_and_consoles_are_findable():
    def found(q):
        return {spec.id for _, spec in match_intents(q)}

    assert "vpn" in found("vpn")
    assert "windowsdefender" in found("antivirus")
    assert "diskmgmt" in found("disk management")
    assert "services" in found("services")
    assert "signinoptions" in found("windows hello")
    assert "taskschd" in found("scheduled tasks")


def test_msc_consoles_open_without_asking():
    pol = LaunchPolicy()
    r = Result("Services", Kind.COMMAND, ActionType.LAUNCH, r"C:\Windows\System32\services.msc",
               source_plugin="intents")
    assert pol.decide(r).verdict is Verdict.OPEN


def test_exe_tools_ask_first():
    pol = LaunchPolicy()
    r = Result("System Configuration", Kind.COMMAND, ActionType.LAUNCH, r"C:\Windows\System32\msconfig.exe",
               source_plugin="intents")
    assert pol.decide(r).verdict is Verdict.CONFIRM


def test_ms_settings_opens_without_asking():
    pol = LaunchPolicy()
    r = Result("Display settings", Kind.COMMAND, ActionType.OPEN_URI, "ms-settings:display",
               source_plugin="intents")
    assert pol.decide(r).verdict is Verdict.PASSTHROUGH


def test_intent_result_labels_console_rows_as_system_tools():
    spec = next(s for s in INTENTS if s.id == "devmgmt")
    row = intent_result(spec, 100.0)
    assert row.badge == "System tool" and row.kind is Kind.COMMAND


def test_registry_editor_is_not_in_the_catalog():
    assert all("regedit" not in s.target.lower() for s in INTENTS)
