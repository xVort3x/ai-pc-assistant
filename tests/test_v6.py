"""v6: /t translator picker keys, details hover highlight, Alt+V clipboard, /c clipboard command."""
from __future__ import annotations

import io
import json
import os
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.bootstrap import build_services  # noqa: E402
from pcassistant.core.models import Mode, SearchContext  # noqa: E402
from pcassistant.plugins.app_index import AppEntry  # noqa: E402
from pcassistant.plugins.ask_ai import AskAIPlugin  # noqa: E402
from pcassistant.plugins.clipboard import ClipboardPlugin  # noqa: E402
from pcassistant.core.clipboard import ClipboardHistory  # noqa: E402
from pcassistant.core.settings import Settings  # noqa: E402
from pcassistant.ui.details_panel import _ActionRow, _HoverRow  # noqa: E402
from pcassistant.ui.main_window import LauncherWindow  # noqa: E402
from tests.helpers import FakeBackend, builtin_preview  # noqa: E402

APPS = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application", {"Path": r"C:\Apps\Claude.lnk"})]


class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_slash_c_is_a_clipboard_command(tmp_path):
    h = ClipboardHistory(tmp_path / "c.json"); h.add("hello world")
    p = ClipboardPlugin(h)
    assert p.command("/c") == "" and p.command("/c hello") == "hello"
    assert p.command("/calc") is None
    assert p.search("/c", SearchContext())[0].target == "hello world"


def test_t_rows_point_at_google_and_need_no_key():
    ai = AskAIPlugin(lambda: Settings(), lambda: False)          # no key at all
    row = ai.search("/t hola, ¿cómo estás?", SearchContext())[0]
    assert row.details["auto_translate"] is True and row.details["target"] == "English"
    assert row.badge == "Translate" and "Google Translate" in row.subtitle
    english = ai.search("/t how are you today", SearchContext())[0]
    assert english.details["target"] == "" and "pick the language" in english.subtitle


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture
def ui6(qapp, tmp_path):
    seen = []
    payload = b'data: {"candidates":[{"content":{"parts":[{"text":"Hola"}]}}]}\n\n'

    def opener(req, timeout=0):
        seen.append(json.loads(req.data))
        return FakeResp(payload)

    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS], ai_opener=opener)
    svc.index.refresh(); svc.settings.set_api_key("k"); svc.settings.save()
    builtin_preview(svc)
    roots = {n: str(tmp_path) for n in ("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc, seen
    w.preview.close(); w.details.close(); w.help.close(); w.close()


def test_alt_v_opens_clipboard_history(ui6):
    w, svc, _seen = ui6
    svc.clipboard.add("copied earlier")
    QTest.keyClick(w.edit, Qt.Key.Key_V, Qt.KeyboardModifier.AltModifier)
    assert w.edit.text().startswith("clip")
    assert any(r.result and r.result.title == "copied earlier" for r in w.model.rows)


def test_english_t_opens_the_translator_window(ui6, monkeypatch):
    from pcassistant.core import gtranslate
    monkeypatch.setattr(gtranslate, "translate",
                        lambda text, target, source="auto", key="": (f"[{target}] {text}", "en"))
    w, _svc, _seen = ui6
    w.edit.setText("/t good morning my friend"); w._refresh()
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert w.translate.isVisible()
    assert w.translate.left.box.toPlainText() == "good morning my friend"
    assert w.translate.right.box.toPlainText().startswith("[")
    assert w.translate.right.status.text() == "Detected: English"
    assert w.stack.currentIndex() == 0 and not _seen            # no Gemini call was made


def test_escape_closes_the_translator(ui6, monkeypatch):
    from pcassistant.core import gtranslate
    monkeypatch.setattr(gtranslate, "translate",
                        lambda text, target, source="auto", key="": ("hola", "en"))
    w, _svc, _seen = ui6
    w.edit.setText("/t good morning my friend"); w._refresh()
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert w.translate.isVisible()
    QTest.keyClick(w.translate, Qt.Key.Key_Escape)
    assert not w.translate.isVisible()


def test_details_rows_highlight_under_the_cursor(ui6):
    w, _svc, _seen = ui6
    w.edit.setText("claude"); w._refresh()
    w.list.setCurrentIndex(w.model.index(w.model.first_selectable()))
    w._toggle_details()
    rows = w.details.findChildren(_HoverRow)
    assert rows and any(isinstance(r, _ActionRow) for r in rows)
    assert len(rows) > len(w.details.findChildren(_ActionRow))      # Information rows highlight too
    row = rows[0]
    assert not row._hovered
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QEnterEvent
    row.enterEvent(QEnterEvent(QPointF(4, 4), QPointF(4, 4), QPointF(4, 4)))
    assert row._hovered
    row.leaveEvent(QEvent(QEvent.Type.Leave))
    assert not row._hovered


# ---------------------------------------------------------------- v6 motion + sound
def test_choosing_a_source_sends_a_from_instruction(ui6, monkeypatch):
    from pcassistant.core import gtranslate
    monkeypatch.setattr(gtranslate, "translate",
                        lambda text, target, source="auto", key="": ("Hola", "en"))
    w, _svc, seen = ui6
    w.translate.show_panel(None, "good morning", "Spanish")
    w.translate.src_combo.setCurrentIndex(w.translate.src_combo.findData("en"))
    w.translate._ask_gemini()
    assert seen[-1]["contents"][0]["parts"][0]["text"].startswith("from English to Spanish")
    assert "Hola" in w.answer.toPlainText()


def test_sound_cues_are_valid_wav_payloads():
    import io
    import wave
    from pcassistant.ui.sounds import SOUND_NAMES, wav_bytes
    for name in SOUND_NAMES:
        with wave.open(io.BytesIO(wav_bytes(name))) as w:
            assert w.getnchannels() == 1 and w.getframerate() > 0 and w.getnframes() > 0


def test_sound_player_is_silent_when_disabled():
    from pcassistant.ui.sounds import SoundPlayer
    SoundPlayer(enabled=False).play("open")          # must be a no-op, not an exception


def test_settings_round_trip_the_sound_toggle(tmp_path):
    from pcassistant.core.settings import SettingsStore
    store = SettingsStore(tmp_path / "settings.json")
    store.value.sounds_enabled = False
    store.save()
    assert SettingsStore(tmp_path / "settings.json").value.sounds_enabled is False


def test_settings_round_trip_the_animation_toggle(tmp_path):
    from pcassistant.core.settings import SettingsStore
    store = SettingsStore(tmp_path / "settings.json")
    assert store.value.animations_enabled is True
    store.value.animations_enabled = False
    store.save()
    assert SettingsStore(tmp_path / "settings.json").value.animations_enabled is False


def test_preview_zoom_animates_to_the_requested_level(ui6):
    from PySide6.QtCore import QVariantAnimation
    w, _svc, _seen = ui6
    w.preview.animate = True
    w.preview._set_zoom(1.6)
    assert w.preview._zoom_anim.state() == QVariantAnimation.State.Running
    w.preview._zoom_anim.setCurrentTime(w.preview._zoom_anim.duration())
    assert w.preview.zoom_lab.text() == "160%"


def test_text_preview_uses_the_web_engine_and_ctrl_wheel_zoom(ui6, tmp_path):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from pcassistant.ui.preview_panel import PreviewWebView
    w, _svc, _seen = ui6
    (tmp_path / "note.txt").write_text("\n".join(f"line {i}" for i in range(120)))
    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp_path))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "note.txt")
    w.list.setCurrentIndex(w.model.index(i)); w._toggle_preview()
    view = w.preview.findChild(PreviewWebView)
    assert view is not None
    before = w.preview._zoom
    wheel = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 120),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(view, wheel)
    assert w.preview._zoom > before


def test_image_preview_uses_the_drag_pan_canvas(ui6, tmp_path):
    from PySide6.QtGui import QImage
    from pcassistant.ui.preview_panel import _PanScrollArea
    w, _svc, _seen = ui6
    QImage(80, 60, QImage.Format.Format_RGB32).save(str(tmp_path / "pic.png"))
    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp_path))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "pic.png")
    w.list.setCurrentIndex(w.model.index(i)); w._toggle_preview()
    assert w.preview.kind == "image"
    assert w.preview.findChild(_PanScrollArea) is not None


def test_markdown_preview_renders_prose_not_raw_markup(ui6, tmp_path):
    from pcassistant.ui.preview_panel import PreviewWebView
    w, _svc, _seen = ui6
    (tmp_path / "guide.md").write_text("# Project guide\n\n- one\n- two\n")
    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp_path))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "guide.md")
    w.list.setCurrentIndex(w.model.index(i)); w._toggle_preview()
    assert w.preview._light is True
    assert w.preview.findChild(PreviewWebView) is not None
    html = w.preview._data.html
    assert "Project guide" in html and "<h1" in html and "# Project guide" not in html


def _make_docx(path, body: str):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


DOCX_BODY = (
    '<w:p><w:pPr><w:pStyle w:val="Title"/><w:jc w:val="center"/></w:pPr>'
    '<w:r><w:rPr><w:b/></w:rPr><w:t>Project Report</w:t></w:r></w:p>'
    '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
    '<w:r><w:t>Error #1 Example:</w:t></w:r></w:p>'
    '<w:p><w:r><w:t xml:space="preserve">A </w:t></w:r>'
    '<w:r><w:rPr><w:b/></w:rPr><w:t>bold</w:t></w:r>'
    '<w:r><w:t xml:space="preserve"> and </w:t></w:r>'
    '<w:r><w:rPr><w:i/></w:rPr><w:t>italic</w:t></w:r>'
    '<w:r><w:t xml:space="preserve"> sentence.</w:t></w:r></w:p>'
    '<w:p><w:pPr><w:ind w:left="720"/></w:pPr>'
    '<w:r><w:t>Indented example</w:t></w:r></w:p>'
)


def test_docx_preview_keeps_document_structure_and_typography(ui6, tmp_path):
    from pcassistant.core.preview import build_preview
    from pcassistant.ui.preview_panel import PreviewWebView
    w, _svc, _seen = ui6
    _make_docx(tmp_path / "report.docx", DOCX_BODY)

    data = build_preview(str(tmp_path / "report.docx"), max_lines=12_000, max_chars=400_000)
    assert data.kind == "text" and data.html
    assert '<h1 class="title"' in data.html and "text-align:center" in data.html
    assert "<h2>Error #1 Example:</h2>" in data.html
    assert "font-weight:700" in data.html and "font-style:italic" in data.html
    assert "margin-left:48px" in data.html

    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp_path))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "report.docx")
    w.list.setCurrentIndex(w.model.index(i)); w._toggle_preview()
    assert w.preview.kind == "text" and w.preview._light is True
    assert w.preview._paper is True                    # Word's black runs need a white page
    assert w.preview.findChild(PreviewWebView) is not None
    html = w.preview._data.html
    assert "<h2>Error #1 Example:</h2>" in html
    assert "Project Report" in html and "Error #1 Example:" in html
    assert "bold" in html and "italic" in html and "Indented example" in html
    assert "<w:p" not in html and "<w:t" not in html


def test_docx_preview_resolves_heading_alignment_from_styles(tmp_path):
    from pcassistant.core.textextract import docx_html
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    doc = (f'<?xml version="1.0"?><w:document xmlns:w="{ns}"><w:body>'
           '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
           '<w:r><w:t>Centered Title</w:t></w:r></w:p></w:body></w:document>')
    styles = (f'<?xml version="1.0"?><w:styles xmlns:w="{ns}">'
              '<w:style w:type="paragraph" w:styleId="Heading1">'
              '<w:name w:val="heading 1"/><w:pPr><w:jc w:val="center"/></w:pPr>'
              '</w:style></w:styles>')
    path = tmp_path / "styled.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)
    html = docx_html(str(path))
    assert '<h1 class="title"' in html and "text-align:center" in html
    assert "Centered Title" in html


def test_docx_preview_renders_tables_as_tables(ui6, tmp_path):
    from pcassistant.ui.preview_panel import PreviewWebView
    w, _svc, _seen = ui6
    table = ('<w:tbl><w:tr><w:tc><w:p><w:r><w:t>File</w:t></w:r></w:p></w:tc>'
             '<w:tc><w:p><w:r><w:t>Preview</w:t></w:r></w:p></w:tc></w:tr>'
             '<w:tr><w:tc><w:p><w:r><w:t>report.docx</w:t></w:r></w:p></w:tc>'
             '<w:tc><w:p><w:r><w:t>Formatted document</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
    _make_docx(tmp_path / "table.docx", table)
    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp_path))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "table.docx")
    w.list.setCurrentIndex(w.model.index(i)); w._toggle_preview()
    assert w.preview.findChild(PreviewWebView) is not None
    html = w.preview._data.html
    assert "Formatted document" in html
    assert "<table" in html


def _make_xlsx(path):
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    shared = (f'<?xml version="1.0"?><sst xmlns="{ns}">'
              '<si><t>Name</t></si><si><t>Amount</t></si>'
              '<si><t>Alice</t></si><si><t>Bob</t></si></sst>')
    sheet = (f'<?xml version="1.0"?><worksheet xmlns="{ns}"><sheetData>'
             '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
             '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>1200</v></c></row>'
             '<row r="3"><c r="A3" t="s"><v>3</v></c><c r="B3"><v>3400</v></c></row>'
             '</sheetData></worksheet>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/sharedStrings.xml", shared)
        z.writestr("xl/worksheets/sheet1.xml", sheet)


def _make_pptx(path):
    p_ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
    a_ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
    slide = (f'<?xml version="1.0"?><p:sld xmlns:p="{p_ns}" xmlns:a="{a_ns}"><p:cSld><p:spTree>'
             '<p:sp><p:nvSpPr><p:cNvPr id="1" name="Title 1"/><p:nvPr><p:ph type="title"/></p:nvPr>'
             '</p:nvSpPr><p:txBody><a:bodyPr/><a:p><a:r><a:t>Quarterly Review</a:t></a:r></a:p>'
             '</p:txBody></p:sp>'
             '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Content 2"/><p:nvPr/></p:nvSpPr>'
             '<p:txBody><a:bodyPr/><a:p><a:pPr><a:buChar char="•"/></a:pPr>'
             '<a:r><a:t>Revenue is up</a:t></a:r></a:p>'
             '<a:p><a:pPr><a:buChar char="•"/></a:pPr>'
             '<a:r><a:t>Costs are flat</a:t></a:r></a:p></p:txBody></p:sp>'
             '</p:spTree></p:cSld></p:sld>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ppt/slides/slide1.xml", slide)


def test_xlsx_preview_renders_rows_as_a_table(ui6, tmp_path):
    from pcassistant.core.preview import build_preview
    w, _svc, _seen = ui6
    _make_xlsx(tmp_path / "budget.xlsx")
    data = build_preview(str(tmp_path / "budget.xlsx"), max_lines=12_000, max_chars=400_000)
    assert data.kind == "text" and "<table>" in data.html
    assert "Alice" in data.html and "3400" in data.html

    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp_path))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "budget.xlsx")
    w.list.setCurrentIndex(w.model.index(i)); w._toggle_preview()
    from pcassistant.ui.preview_panel import PreviewWebView
    assert w.preview.findChild(PreviewWebView) is not None
    html = w.preview._data.html
    assert "Name" in html and "Amount" in html and "Alice" in html and "3400" in html


def test_pptx_preview_renders_slides_and_bullets(ui6, tmp_path):
    from pcassistant.core.preview import build_preview
    w, _svc, _seen = ui6
    _make_pptx(tmp_path / "deck.pptx")
    data = build_preview(str(tmp_path / "deck.pptx"), max_lines=12_000, max_chars=400_000)
    assert data.kind == "text" and "<h2>Quarterly Review</h2>" in data.html
    assert "Revenue is up" in data.html and "Costs are flat" in data.html

    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp_path))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "deck.pptx")
    w.list.setCurrentIndex(w.model.index(i)); w._toggle_preview()
    from pcassistant.ui.preview_panel import PreviewWebView
    assert w.preview.findChild(PreviewWebView) is not None
    html = w.preview._data.html
    assert "Slide 1" in html and "Quarterly Review" in html and "Revenue is up" in html


def test_quick_look_text_uses_the_full_file_and_scrolls(ui6, tmp_path):
    from PySide6.QtWidgets import QTextBrowser
    w, _svc, _seen = ui6
    (tmp_path / "long.txt").write_text("\n".join(f"line {i}" for i in range(600)))
    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp_path))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "long.txt")
    w.list.setCurrentIndex(w.model.index(i))
    w._toggle_preview()
    assert w.preview.kind == "text"
    from pcassistant.ui.preview_panel import PreviewWebView
    view = w.preview.findChild(PreviewWebView)
    assert view is not None
    assert "line 599" in w.preview._data.html
    QApplication.processEvents()

