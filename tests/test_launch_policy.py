import pytest

from pcassistant.core.launch_policy import LaunchPolicy, TrustLevel, Verdict, extension_of
from pcassistant.core.models import ActionType, Kind, Result
from tests.helpers import app, res

P = LaunchPolicy()


@pytest.mark.parametrize("src", ["app_launcher", "recent_apps", "pinned_apps"])
@pytest.mark.parametrize("target", [r"C:\Apps\Chrome.lnk", r"C:\x\setup.exe", r"shell:AppsFolder\Spotify!App",
                                    r"C:\x\run.bat"])
def test_level1_trusted_sources_launch_immediately(src, target):
    d = P.decide(app(target, src))
    assert (d.verdict, d.level) == (Verdict.LAUNCH_NOW, TrustLevel.TRUSTED)


@pytest.mark.parametrize("name", ["budget.xlsx", "notes.docx", "lecture.mp4", "photo.JPG", "README", "a.exe.txt",
                                  "archive.zip", "notes.pdf"])
def test_level2_ordinary_files_open_without_warning(name):
    d = P.decide(res("C:\\Users\\k\\" + name, "file_search"))
    assert (d.verdict, d.level) == (Verdict.OPEN, TrustLevel.ORDINARY)


@pytest.mark.parametrize("name", ["setup.exe", "cleanup.bat", "deploy.ps1", "installer.msi", "registry.reg",
                                  "x.cmd", "x.py", "x.vbs", "SETUP.EXE", "a.txt.exe", "evil.exe.",
                                  "evil.exe ", "evil.EXE.. ", "x.scr", "x.hta", "x.jar"])
def test_level3_executables_always_need_confirmation(name):
    d = P.decide(res("C:\\dl\\" + name, "file_search"))
    assert (d.verdict, d.level) == (Verdict.CONFIRM, TrustLevel.EXECUTABLE), name


@pytest.mark.parametrize("name", ["x.lnk"])
def test_lnk_files_open_without_warning(name):
    d = P.decide(res(r"C:\\dl\\" + name, "file_search"))
    assert (d.verdict, d.level) == (Verdict.OPEN, TrustLevel.ORDINARY), name


@pytest.mark.parametrize("src", ["", "calculator", "web_search", "evil_plugin", "APP_LAUNCHER", "app_launcher "])
def test_unknown_or_spoofed_sources_are_not_trusted(src):
    assert P.decide(res(r"C:\x\setup.exe", src)).verdict is Verdict.CONFIRM


def test_same_file_different_origin_different_level():
    assert P.decide(app(r"C:\Chrome\chrome.exe", "app_launcher")).verdict is Verdict.LAUNCH_NOW
    assert P.decide(res(r"C:\Chrome\chrome.exe", "file_search")).verdict is Verdict.CONFIRM


def test_run_as_administrator_always_confirms_even_for_trusted():
    d = P.decide(app(r"C:\x\Chrome.lnk"), elevated=True)
    assert d.verdict is Verdict.CONFIRM


def test_folders_open_normally():
    r = res(r"C:\Users\k\Documents", "file_search", Kind.FOLDER, ActionType.OPEN_PATH)
    assert P.decide(r).verdict is Verdict.OPEN


@pytest.mark.parametrize("target", [r"shell:AppsFolder\x", r"\\server\share\f.docx", "ms-msdt:/id", "file://x/y.txt"])
def test_special_targets_from_untrusted_sources_confirm(target):
    assert P.decide(res(target, "file_search")).verdict is Verdict.CONFIRM


def test_passthrough_actions():
    copy = Result("1", Kind.CALC, ActionType.COPY_TEXT, "1")
    browse = res(r"C:\x", "file_search", Kind.FOLDER, ActionType.BROWSE)
    web = Result("w", Kind.WEB, ActionType.OPEN_URL, "https://www.google.com/search?q=a")
    for r in (copy, browse, web):
        assert P.decide(r).verdict is Verdict.PASSTHROUGH


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///c:/x.exe", "ms-settings:", "calc.exe"])
def test_non_http_urls_denied(url):
    assert P.decide(Result("w", Kind.WEB, ActionType.OPEN_URL, url)).verdict is Verdict.DENY


def test_extension_of():
    assert extension_of(r"C:\a\b.TXT") == ".txt"
    assert extension_of("x.exe ") == ".exe"
    assert extension_of(r"C:\a\folder\\") == ""
