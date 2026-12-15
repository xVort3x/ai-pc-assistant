"""Images in previews: Office packages inline their pictures, markdown/HTML inline local ones."""
from __future__ import annotations

import os
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QBrush, QFont, QImage, QPainter, QPixmap, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.core import docpreview  # noqa: E402
from pcassistant.core.docpreview import render_text_html  # noqa: E402
from pcassistant.core.textextract import docx_html, image_data_uri, pptx_html  # noqa: E402
from pcassistant.ui import widgets  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
    from pcassistant.ui.widgets import clear_caches

    clear_caches()


def _png(path) -> bytes:
    QImage(4, 4, QImage.Format.Format_RGB32).save(str(path), "PNG")
    return path.read_bytes()


def _make_docx_with_picture(path, png: bytes) -> None:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    doc_body = (
        '<w:p><w:r><w:t>Hello</w:t></w:r></w:p>'
        '<w:p><w:r><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
        '<wp:blip r:id="rId1"/></wp:inline></w:drawing></w:r></w:p>'
    )
    doc = (
        f'<?xml version="1.0"?><w:document xmlns:w="{ns}" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<w:body>{doc_body}</w:body></w:document>"
    )
    rels = (
        '<?xml version="1.0"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="media/image1.png"/></Relationships>'
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", doc)
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("word/media/image1.png", png)


def test_docx_html_inlines_the_referenced_picture(tmp_path):
    path = tmp_path / "report.docx"
    _make_docx_with_picture(path, _png(tmp_path / "img.png"))
    html = docx_html(str(path))
    assert "Hello" in html
    assert '<img class="doc-img"' in html
    assert "data:image/png;base64," in html
    assert image_data_uri("a.png", _png(tmp_path / "b.png")).startswith("data:image/png;base64,")


def test_docx_html_keeps_an_image_only_paragraph(tmp_path):
    path = tmp_path / "shot.docx"
    _make_docx_with_picture(path, _png(tmp_path / "img.png"))
    html = docx_html(str(path))
    assert html.count('<img class="doc-img"') == 1


def test_pptx_html_inlines_slide_pictures(tmp_path):
    ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
    slide = (
        f'<?xml version="1.0"?><p:sld xmlns:p="{ns}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<p:cSld><p:spTree>'
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Pic"/></p:nvSpPr><p:spPr/>'
        '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:blip><a:rEmbed r:id="rId1"/></a:blip></a:r></a:p>'
        "</p:txBody></p:sp>"
        "</p:spTree></p:cSld></p:sld>"
    )
    rels = (
        '<?xml version="1.0"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="../media/image1.png"/></Relationships>'
    )
    with zipfile.ZipFile(tmp_path / "deck.pptx", "w") as z:
        z.writestr("ppt/slides/slide1.xml", slide)
        z.writestr("ppt/slides/_rels/slide1.xml.rels", rels)
        z.writestr("ppt/media/image1.png", _png(tmp_path / "img.png"))
    html = pptx_html(str(tmp_path / "deck.pptx"))
    assert '<img class="doc-img"' in html
    assert "data:image/png;base64," in html


def test_epub_html_inlines_local_pictures(tmp_path):
    content = (
        '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/opf">'
        "<body><h1>Book</h1><img src=\"images/cover.png\" alt=\"Cover\"/></body></html>"
    )
    with zipfile.ZipFile(tmp_path / "book.epub", "w") as z:
        z.writestr("OEBPS/content.xhtml", content)
        z.writestr("OEBPS/images/cover.png", _png(tmp_path / "cover.png"))
    html = docpreview.epub_html(str(tmp_path / "book.epub"))
    assert '<img class="doc-img"' in html
    assert "data:image/png;base64," in html


def test_markdown_html_inlines_a_local_picture(tmp_path):
    QImage(4, 4, QImage.Format.Format_RGB32).save(str(tmp_path / "chart.png"), "PNG")
    md = tmp_path / "notes.md"
    md.write_text("# Notes\n\n![Chart](chart.png)\n", encoding="utf-8")
    html = render_text_html(str(md), md.read_text(encoding="utf-8"))
    assert '<img class="doc-img"' in html
    assert "data:image/png;base64," in html


def test_local_image_reader_stays_inside_the_document_folder(tmp_path):
    QImage(4, 4, QImage.Format.Format_RGB32).save(str(tmp_path / "chart.png"), "PNG")
    reader = docpreview.local_image_reader(str(tmp_path))
    assert reader("chart.png").startswith("data:image/png;base64,")
    assert reader("../" + "nope.png") == ""          # outside the folder: not followed


def test_file_type_tiles_are_the_brand_marks(qapp):
    marks: dict[str, QPixmap] = {}
    for ext, color in (("docx", "#2b579a"), ("pdf", "#d93025"), ("png", "#8f6bff")):
        pm = widgets._file_tile(ext, 32)
        assert pm is not None and not pm.isNull()
        marks[ext] = pm
    assert marks["docx"].toImage() != marks["pdf"].toImage()
    assert marks["docx"].toImage() != marks["png"].toImage()


def test_file_type_tile_marks_exist_for_the_common_kinds():
    assert "docx" in widgets._TYPE_TILES and "pdf" in widgets._TYPE_TILES and "png" in widgets._TYPE_TILES
    assert widgets._file_tile("docx", 16) is not None
    assert widgets._file_tile("pdf", 16) is not None
    assert widgets._file_tile("png", 16) is not None
    assert widgets._file_tile("not_a_kind", 16) is None
