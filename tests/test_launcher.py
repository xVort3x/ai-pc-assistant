import pytest

from pcassistant.core.launcher import Launcher, build_plan
from tests.helpers import FakeBackend


@pytest.mark.parametrize("target", [r"C:\a\x.exe", r"C:\a\x.lnk", r"C:\a\x.bat", r"C:\a\x.cmd", r"C:\a\x.reg",
                                    r"C:\a\notes.docx", r"shell:AppsFolder\Spotify!App"])
def test_shell_launched_types_use_startfile(target):
    assert build_plan(target).kind == "startfile"


def test_powershell_script_runs_through_powershell_file():
    p = build_plan(r"C:\a b\deploy.ps1")
    assert p.kind == "run" and p.args[0] == "powershell.exe" and p.args[-2:] == ("-File", r"C:\a b\deploy.ps1")
    assert p.new_console


def test_python_and_msi():
    assert build_plan(r"C:\a\x.py").args == ("py", r"C:\a\x.py")
    assert build_plan(r"C:\a\x.msi").args == ("msiexec", "/i", r"C:\a\x.msi")


def test_args_are_a_list_never_a_shell_string():
    p = build_plan(r"C:\a & b\x y.ps1")
    assert isinstance(p.args, tuple) and p.args[-1] == r"C:\a & b\x y.ps1"


def test_elevated_plans():
    assert build_plan(r"C:\a\x.exe", elevated=True).kind == "runas"
    ps = build_plan(r"C:\a\x.ps1", elevated=True)
    assert ps.kind == "runas" and ps.target == "powershell.exe" and "-File" in ps.args[0]
    with pytest.raises(ValueError):
        build_plan(r"shell:AppsFolder\x!App", elevated=True)


def test_launcher_executes_via_backend():
    b = FakeBackend()
    assert Launcher(b).launch(r"C:\a\x.exe").ok
    assert b.calls == [("startfile", r"C:\a\x.exe", "C:\\a")] or b.calls[0][0] == "startfile"


def test_missing_file_reports_failure_instead_of_silence():
    r = Launcher(FakeBackend(existing=False)).launch(r"C:\gone\x.exe")
    assert not r.ok and "x.exe" in r.message


def test_backend_exception_becomes_failure():
    class Boom(FakeBackend):
        def startfile(self, *a, **k): raise OSError("denied")
    r = Launcher(Boom()).launch(r"C:\a\x.exe")
    assert not r.ok and "denied" in r.message


def test_the_launcher_itself_blocks_nothing():
    """Policy lives above the launcher; every executable type must be launchable when told to."""
    for ext in ("exe", "lnk", "bat", "cmd", "ps1", "py", "msi", "reg"):
        b = FakeBackend()
        assert Launcher(b).launch(rf"C:\a\x.{ext}").ok, ext
        assert len(b.calls) == 1
