"""Plain text out of files, for content search and the preview panel. Pure stdlib, no network."""
from __future__ import annotations

import base64
import html as _html
import os
import posixpath
import re
import zipfile
from xml.etree import ElementTree

TEXT_EXTS = frozenset({
    "txt", "text", "md", "markdown", "mdown", "mkd", "mkdn", "mdx", "rst", "log", "csv", "tsv",
    "json", "jsonl", "ndjson", "geojson", "jsonc", "xml", "xsl", "xslt", "xsd", "plist", "resx",
    "yml", "yaml", "toml", "ini", "cfg", "conf", "env", "properties", "editorconfig", "gitconfig",
    "gitignore", "gitattributes", "npmrc", "yarnrc", "nvmrc", "prettierrc", "eslintrc", "babelrc",
    "lock", "manifest", "inf", "reg", "desktop", "url", "service", "socket", "timer", "rules",
    "py", "pyw", "pyi", "js", "jsx", "mjs", "cjs", "ts", "tsx", "html", "htm", "xhtml", "xht",
    "shtml", "css", "scss", "sass", "less", "java", "kt", "kts", "c", "h", "cpp", "cxx", "hpp",
    "hxx", "cc", "cs", "go", "rs", "rb", "php", "sql", "sh", "bash", "zsh", "fish", "bat", "cmd",
    "ps1", "psm1", "psd1", "lua", "swift", "tex", "latex", "srt", "vtt", "lrc", "ass", "ssa",
    "vb", "vbs", "asm", "s", "m", "mm", "dart", "scala", "clj", "cljs", "ex", "exs", "erl",
    "hrl", "fs", "fsx", "jl", "nim", "zig", "sol", "vue", "svelte", "astro", "graphql", "gql",
    "proto", "thrift", "ipynb", "rmd", "adoc", "asciidoc", "org", "textile", "wiki", "mediawiki",
    "bib", "ris", "enw", "eml", "ics", "vcf", "m3u", "m3u8", "pls", "cue", "nfo", "readme",
    "diff", "patch", "dockerfile", "makefile", "cmake", "mk", "gradle", "groovy", "r", "pl",
    "pm", "tcl", "awk", "sed", "v", "vh", "sv", "vhd", "vhdl", "nasm", "wat",
})
ZIP_EXTS = frozenset({"docx", "pptx", "xlsx"})
MAX_READ = 1_500_000          # bytes read per file for search
MAX_ZIP_XML = 4_000_000       # decompressed bytes we are willing to parse from an Office file
MAX_IMAGE = 4_000_000         # raw bytes of one embedded picture
MAX_IMAGE_TOTAL = 14_000_000  # all pictures inlined into one preview
MAX_IMAGES = 40


def ext_of(path: str) -> str:
    return os.path.splitext(path)[1][1:].lower()


def is_searchable(path: str) -> bool:
    e = ext_of(path)
    return e in TEXT_EXTS or e in ZIP_EXTS


def _strip_xml(data: bytes, sep: str) -> str:
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return ""
    parts: list[str] = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in ("t", "v") and el.text:
            parts.append(el.text)
        elif tag in ("p", "br", "tr", "si") and parts and parts[-1] != "\n":
            parts.append("\n")
    return re.sub(r"[ \t]+\n", "\n", "".join(parts) if sep == "" else sep.join(parts))


def _office_text(path: str, limit: int) -> str | None:
    e = ext_of(path)
    wanted = {"docx": ["word/document.xml"], "xlsx": ["xl/sharedStrings.xml"]}.get(e)
    try:
        with zipfile.ZipFile(path) as z:
            if e == "pptx":
                wanted = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                                key=lambda n: int(re.findall(r"\d+", n)[0]))
            out, total = [], 0
            for name in wanted or []:
                info = z.getinfo(name)
                if info.file_size > MAX_ZIP_XML:                 # zip-bomb guard
                    continue
                out.append(_strip_xml(z.read(name), ""))
                total += len(out[-1])
                if total >= limit:
                    break
            return "\n".join(out)[:limit] if out else ""
    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError):
        return None


# ------------------------------------------------------------------ rich Word preview
#
# `extract_text` flattens Office files because content search only needs words. The preview is
# different: a .docx should look like the document the author wrote, so we keep the paragraph
# structure, heading styles, bold/italic runs, alignment, indentation and simple tables.
#
# The output is deliberately small, semantic HTML. Qt's rich-text engine renders it with the
# stylesheet in `ui/preview_panel.py`, which keeps zooming and the paper background consistent.

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _attr(el, name: str) -> str | None:
    """Attribute lookup that ignores the namespace prefix (`w:val` vs `val`)."""
    for key, value in el.attrib.items():
        if _local(key) == name:
            return value
    return None


def _child(el, name: str):
    return next((c for c in el if _local(c.tag) == name), None)


def _flag(el, name: str) -> bool:
    """A Word boolean property: present means true unless it explicitly says false/off/0."""
    prop = _child(el, name)
    if prop is None:
        return False
    return (_attr(prop, "val") or "true").lower() not in ("0", "false", "off", "none")


def _twips(value: str | None) -> int:
    try:
        return max(0, int(round(int(value or 0) / 15)))          # 1440 twips = 96 px
    except (TypeError, ValueError):
        return 0


def _esc(text: str) -> str:
    return _html.escape(text, quote=False)


# ------------------------------------------------------------------ embedded pictures
#
# Office, OpenDocument and EPUB files keep their pictures inside the package. The preview page
# cannot read files (no file access, no network), so each picture is inlined as a `data:` URI;
# the page's CSP allows exactly that and nothing else.

_IMAGE_HEADS = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
    (b"BM", "image/bmp"),
)


def image_mime(name: str, data: bytes) -> str:
    """The media type of a picture, read from its bytes first and its name second."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    for head, mime in _IMAGE_HEADS:
        if data.startswith(head):
            return mime
    low = (name or "").lower()
    if low.endswith(".svg"):
        return "image/svg+xml"
    if low.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if low.endswith(".png"):
        return "image/png"
    return ""


def image_data_uri(name: str, data: bytes) -> str:
    """A ``data:`` URI for a picture, or '' when it is not one or is too large to inline."""
    mime = image_mime(name, data)
    if not mime or not data or len(data) > MAX_IMAGE:
        return ""
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _image_tag(src: str) -> str:
    return f'<img class="doc-img" src="{src}"/>'


def _part_images(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    """rId -> data URI for every picture one OOXML part (document, slide, sheet) references."""
    folder, filename = posixpath.split(part)
    rels_name = f"{folder}/_rels/{filename}.rels" if folder else f"_rels/{filename}.rels"
    try:
        info = z.getinfo(rels_name)
        if info.file_size > MAX_ZIP_XML:                         # zip-bomb guard
            return {}
        root = ElementTree.fromstring(z.read(rels_name))
    except (KeyError, OSError, RuntimeError, ElementTree.ParseError):
        return {}
    out: dict[str, str] = {}
    total = 0
    for rel in root:
        if _local(rel.tag) != "Relationship":
            continue
        rid, target = _attr(rel, "Id") or "", _attr(rel, "Target") or ""
        if not rid or not target or (_attr(rel, "TargetMode") or "").lower() == "external":
            continue
        name = (target.lstrip("/") if target.startswith("/")
                else posixpath.normpath(posixpath.join(folder, target)))
        try:
            info = z.getinfo(name)
            if info.file_size > MAX_IMAGE or total + info.file_size > MAX_IMAGE_TOTAL:
                continue
            uri = image_data_uri(name, z.read(name))
        except (KeyError, OSError, RuntimeError):
            continue
        if uri:
            out[rid] = uri
            total += info.file_size
        if len(out) >= MAX_IMAGES:
            break
    return out


def zip_gallery(z: zipfile.ZipFile, prefix: str = "", limit: int = 12) -> str:
    """A gallery of the pictures stored under ``prefix`` in a package (Excel sheets, ODS)."""
    out: list[str] = []
    total = 0
    for name in sorted(n for n in z.namelist() if n.startswith(prefix) and not n.endswith("/")):
        try:
            info = z.getinfo(name)
            if info.file_size > MAX_IMAGE or total + info.file_size > MAX_IMAGE_TOTAL:
                continue
            uri = image_data_uri(name, z.read(name))
        except (KeyError, OSError, RuntimeError):
            continue
        if uri:
            out.append(_image_tag(uri))
            total += info.file_size
        if len(out) >= limit:
            break
    return "".join(out)


def zip_reader(z: zipfile.ZipFile):
    """A lazy rId/name -> data URI reader over one opened package."""
    cache: dict[str, str] = {}

    def read(name: str) -> str:
        key = (name or "").strip()
        if key in cache:
            return cache[key]
        uri = ""
        try:
            info = z.getinfo(key)
            if info.file_size <= MAX_IMAGE:
                uri = image_data_uri(key, z.read(key))
        except (KeyError, OSError, RuntimeError):
            uri = ""
        cache[key] = uri
        return uri

    return read


def _run_image(el, media: dict[str, str]) -> str:
    """The picture a Word run carries: a drawing, a legacy picture or an embedded object."""
    for node in el.iter():
        if _local(node.tag) not in ("blip", "imagedata"):
            continue
        rid = _attr(node, "embed") or _attr(node, "id")
        if rid and rid in media:
            return _image_tag(media[rid])
    return ""


def _run_html(run, media: dict[str, str] | None = None) -> str:
    rpr = _child(run, "rPr")
    bold = italic = underline = strike = False
    color = ""
    vert = ""
    if rpr is not None:
        bold = _flag(rpr, "b")
        italic = _flag(rpr, "i")
        underline = _flag(rpr, "u")
        strike = _flag(rpr, "strike") or _flag(rpr, "dstrike")
        c = _child(rpr, "color")
        if c is not None:
            v = (_attr(c, "val") or "").strip().lstrip("#")
            if v and v.lower() != "auto" and re.fullmatch(r"[0-9a-fA-F]{6}", v):
                color = f"#{v}"
        va = _child(rpr, "vertAlign")
        if va is not None:
            vert = (_attr(va, "val") or "").lower()

    parts: list[str] = []
    for child in run:
        tag = _local(child.tag)
        if tag == "t":
            parts.append(_esc(child.text or ""))
        elif tag == "tab":
            parts.append("&#160;&#160;&#160;&#160;")
        elif tag in ("br", "cr"):
            parts.append("<br/>")
        elif tag == "noBreakHyphen":
            parts.append("-")
        elif tag == "softHyphen":
            parts.append("&#173;")
        elif tag == "sym":
            char = _attr(child, "char")
            if char:
                try:
                    parts.append(_esc(chr(int(char, 16))))
                except (TypeError, ValueError):
                    pass
        elif tag in ("drawing", "pict", "object") and media:
            # A picture travels inside the run, so it rides the paragraph it sits in.
            parts.append(_run_image(child, media))
    inner = "".join(parts)
    if not inner:
        return ""
    styles = []
    if bold:
        styles.append("font-weight:700")
    if italic:
        styles.append("font-style:italic")
    if underline:
        styles.append("text-decoration:underline")
    elif strike:
        styles.append("text-decoration:line-through")
    if color:
        styles.append(f"color:{color}")
    if vert == "superscript":
        inner = f"<sup>{inner}</sup>"
    elif vert == "subscript":
        inner = f"<sub>{inner}</sub>"
    return f'<span style="{";".join(styles)}">{inner}</span>' if styles else inner


def _inline_html(el, media: dict[str, str] | None = None) -> str:
    """Runs inside a paragraph, including hyperlinks and content controls."""
    out: list[str] = []
    for child in el:
        tag = _local(child.tag)
        if tag == "r":
            out.append(_run_html(child, media))
        elif tag in ("hyperlink", "ins", "smartTag", "sdt", "sdtContent", "customXml", "fldSimple"):
            out.append(_inline_html(child, media))
        # deleted text, bookmarks, proofing marks and paragraph properties are ignored
    return "".join(out)


def _iter_runs(el, media: dict[str, str] | None = None):
    for child in el:
        tag = _local(child.tag)
        if tag == "r":
            yield child
        elif tag in ("hyperlink", "ins", "smartTag", "sdt", "sdtContent", "customXml", "fldSimple"):
            yield from _iter_runs(child, media)


def _plain(el) -> str:
    return _html.unescape(re.sub(r"<[^>]+>", "", _inline_html(el)))


def _all_bold(p, media: dict[str, str] | None = None) -> bool:
    saw = False
    for run in _iter_runs(p, media):
        text = "".join((t.text or "") for t in run if _local(t.tag) == "t")
        if not text.strip():
            continue
        saw = True
        rpr = _child(run, "rPr")
        if rpr is None or not _flag(rpr, "b"):
            return False
    return saw


def _looks_like_label(text: str) -> bool:
    """Short standalone bold lines ("Materials", "Error #1 Example:") are section labels."""
    value = text.strip()
    if not value:
        return False
    if value.endswith(":"):
        return True
    return len(value) <= 60 and not value.endswith((".", "!", "?", ",", ";"))


def _ppr_props(ppr) -> dict:
    """Paragraph properties we care about, in a small flat dict."""
    props: dict = {}
    if ppr is None:
        return props
    jc = _child(ppr, "jc")
    if jc is not None:
        value = (_attr(jc, "val") or "").lower()
        props["align"] = {"center": "center", "right": "right", "end": "right",
                          "both": "justify", "justify": "justify"}.get(value, "")
    ind = _child(ppr, "ind")
    if ind is not None:
        props["left"] = _twips(_attr(ind, "left") or _attr(ind, "start"))
        props["right"] = _twips(_attr(ind, "right") or _attr(ind, "end"))
        props["first_line"] = _twips(_attr(ind, "firstLine"))
        props["hanging"] = _twips(_attr(ind, "hanging"))
    spacing = _child(ppr, "spacing")
    if spacing is not None:
        props["before"] = _twips(_attr(spacing, "before"))
        props["after"] = _twips(_attr(spacing, "after"))
        try:
            props["line"] = int(_attr(spacing, "line") or 0)
        except ValueError:
            props["line"] = 0
        props["line_rule"] = (_attr(spacing, "lineRule") or "auto").lower()
    num = _child(ppr, "numPr")
    if num is not None:
        level = _child(num, "ilvl")
        props["list_level"] = int(_attr(level, "val") or 0) if level is not None else 0
    return props


def _load_styles(z: zipfile.ZipFile) -> dict:
    """Paragraph styles from word/styles.xml, so Heading1's alignment isn't lost."""
    try:
        info = z.getinfo("word/styles.xml")
        if info.file_size > MAX_ZIP_XML:
            return {}
        data = z.read("word/styles.xml")
    except (KeyError, OSError, RuntimeError):
        return {}
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return {}
    styles: dict = {}
    for st in root:
        if _local(st.tag) != "style":
            continue
        sid = _attr(st, "styleId")
        if not sid:
            continue
        based = _child(st, "basedOn")
        styles[sid] = {
            "basedOn": (_attr(based, "val") or "") if based is not None else "",
            "props": _ppr_props(_child(st, "pPr")),
        }
    return styles


def _paragraph_props(p, styles: dict) -> tuple[str, dict]:
    """Resolve the paragraph's style chain, then let direct properties win."""
    ppr = _child(p, "pPr")
    style_id = ""
    if ppr is not None:
        style = _child(ppr, "pStyle")
        if style is not None:
            style_id = _attr(style, "val") or ""

    chain: list[dict] = []
    seen: set[str] = set()
    current = style_id
    while current and current not in seen and current in styles:
        seen.add(current)
        info = styles[current]
        chain.append(info.get("props", {}))
        current = info.get("basedOn", "")

    props: dict = {}
    for inherited in reversed(chain):
        props.update(inherited)
    props.update(_ppr_props(ppr))
    return style_id, props


def _heading_tag(style: str) -> str | None:
    key = re.sub(r"[\s_-]+", "", style).lower()
    if key == "title":
        return "h1"
    if key in ("subtitle",):
        return "p"
    if key.startswith("heading"):
        digits = re.search(r"\d+", key)
        level = int(digits.group()) if digits else 1
        return {1: "h2", 2: "h3", 3: "h4"}.get(level, "h5")
    return None


def _paragraph_html(p, *, first: bool = False, in_table: bool = False,
                    styles: dict | None = None, media: dict[str, str] | None = None) -> str:
    inner = _inline_html(p, media)
    text = _plain(p)
    if not text.strip() and "<br" not in inner and "<img" not in inner:
        # An image-only paragraph (a picture on its own line) is content, not an empty line.
        return ""

    style, props = _paragraph_props(p, styles or {})
    key = re.sub(r"[\s_-]+", "", style).lower()
    align = props.get("align", "")
    left = props.get("left", 0)
    right = props.get("right", 0)
    first_line = props.get("first_line", 0)
    hanging = props.get("hanging", 0)
    line_css = ""
    margin = ""
    list_level = props.get("list_level")
    before = props.get("before", 0)
    after = props.get("after", 0)
    if before or after:
        margin = f"margin-top:{before}px;margin-bottom:{after}px;"
    line_no = props.get("line", 0)
    if line_no > 0 and props.get("line_rule") == "auto":
        line_css = f"line-height:{round(line_no / 240 * 100)}%;"

    tag = _heading_tag(style)
    cls = ""
    if tag == "h1":
        cls = "title"
        align = align or "center"
    elif tag == "p" and key == "subtitle":
        cls = "subtitle"
        align = align or "center"
    elif tag is None and (key in ("quote", "intensequote")):
        tag, cls = "p", "quote"
    elif tag is None and first and _all_bold(p, media) and not text.strip().endswith(":") \
            and (align == "center" or 8 <= len(text.strip()) < 120):
        tag, cls = "h1", "title"
        align = align or "center"
    elif tag is None and _all_bold(p, media) and _looks_like_label(text):
        tag, cls = "p", "label"
    elif tag is None and list_level is not None:
        tag, cls = "p", "bullet"

    if tag is None:
        tag = "p"
    if first and not in_table and tag in ("h2", "h3", "h4", "h5"):
        # The opening heading is the document title, not a blue section label.
        tag = "h1"
        cls = "title" if align == "center" else ""

    css: list[str] = []
    if align:
        css.append(f"text-align:{align}")
    if list_level is not None and cls == "bullet":
        bullet = ("•", "◦", "▪")[min(list_level, 2)]
        inner = f"{bullet}&#160;&#160;{inner}"
        left = left or (24 + list_level * 20)
    if left:
        css.append(f"margin-left:{left}px")
    if right:
        css.append(f"margin-right:{right}px")
    if hanging:
        css.append(f"text-indent:-{hanging}px")
    elif first_line:
        css.append(f"text-indent:{first_line}px")
    if line_css:
        css.append(line_css.rstrip(";"))
    if margin:
        css.append(margin.rstrip(";"))
    class_attr = f' class="{cls}"' if cls else ""
    style_attr = f' style="{";".join(css)}"' if css else ""
    return f"<{tag}{class_attr}{style_attr}>{inner}</{tag}>"


def _block_children(el):
    """Paragraphs and tables, looking through content controls and other wrappers."""
    for child in el:
        tag = _local(child.tag)
        if tag in ("p", "tbl"):
            yield child
        elif tag in ("sdt", "sdtContent", "customXml", "ins", "smartTag"):
            yield from _block_children(child)


def _table_html(tbl, budget: int, styles: dict | None = None, media: dict[str, str] | None = None) -> str:
    rows: list[str] = []
    used = 0
    for tr in (c for c in tbl if _local(c.tag) == "tr"):
        cells: list[str] = []
        trpr = _child(tr, "trPr")
        header = trpr is not None and _child(trpr, "tblHeader") is not None
        for tc in (c for c in tr if _local(c.tag) == "tc"):
            tcpr = _child(tc, "tcPr")
            span = 1
            if tcpr is not None:
                gs = _child(tcpr, "gridSpan")
                if gs is not None:
                    try:
                        span = max(1, int(_attr(gs, "val") or 1))
                    except ValueError:
                        span = 1
            inner = "".join(_paragraph_html(p, in_table=True, styles=styles, media=media)
                            for p in _block_children(tc) if _local(p.tag) == "p")
            used += len(_plain(tc))
            tag = "th" if header else "td"
            colspan = f' colspan="{span}"' if span > 1 else ""
            cells.append(f"<{tag}{colspan}>{inner}</{tag}>")
            if used >= budget:
                break
        if cells:
            rows.append("<tr>" + "".join(cells) + "</tr>")
        if used >= budget:
            break
    return "<table>" + "".join(rows) + "</table>" if rows else ""


def docx_html(path: str, limit: int = MAX_READ) -> str:
    """Formatted HTML for a .docx, or '' when the file can't be read as Word XML.

    This is a preview-only helper; content search keeps using the flat `extract_text`.
    """
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_ZIP_XML:                     # zip-bomb guard
                return ""
            data = z.read("word/document.xml")
            styles = _load_styles(z)
            media = _part_images(z, "word/document.xml")
    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError):
        return ""
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return ""

    body = next((el for el in root.iter() if _local(el.tag) == "body"), None)
    if body is None:
        return ""

    parts: list[str] = []
    used, first = 0, True
    for block in _block_children(body):
        tag = _local(block.tag)
        if tag == "p":
            piece = _paragraph_html(block, first=first, styles=styles, media=media)
            if piece:
                parts.append(piece)
                used += len(_plain(block))
                first = False
        elif tag == "tbl":
            piece = _table_html(block, max(0, limit - used), styles, media)
            if piece:
                parts.append(piece)
                used += len(_plain(block))
                first = False
        if used >= limit:
            break
    return "".join(parts)


# ------------------------------------------------------------------ rich Excel / PowerPoint preview


def _xlsx_strings(z: zipfile.ZipFile) -> list[str]:
    try:
        info = z.getinfo("xl/sharedStrings.xml")
        if info.file_size > MAX_ZIP_XML:
            return []
        root = ElementTree.fromstring(z.read("xl/sharedStrings.xml"))
    except (KeyError, OSError, RuntimeError, ElementTree.ParseError):
        return []
    return ["".join(t.text or "" for t in si.iter() if _local(t.tag) == "t")
            for si in root if _local(si.tag) == "si"]


def _column_index(ref: str) -> int:
    letters = re.match(r"[A-Za-z]+", ref or "")
    if not letters:
        return 0
    value = 0
    for ch in letters.group().upper():
        value = value * 26 + (ord(ch) - 64)
    return max(0, value - 1)


def _xlsx_cell(cell, strings: list[str]) -> str:
    kind = (_attr(cell, "t") or "").lower()
    value = _child(cell, "v")
    raw = (value.text or "") if value is not None else ""
    if kind == "s":
        try:
            return strings[int(raw)]
        except (IndexError, ValueError):
            return ""
    if kind == "inlineStr":
        return "".join(t.text or "" for t in cell.iter() if _local(t.tag) == "t")
    if kind == "b":
        return "TRUE" if raw == "1" else "FALSE"
    return raw


def xlsx_html(path: str, limit: int = MAX_READ) -> str:
    """First worksheet as an HTML table, or '' when it can't be read."""
    try:
        with zipfile.ZipFile(path) as z:
            names = sorted((n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                           key=lambda n: int(re.findall(r"\d+", n)[0]))
            if not names:
                return ""
            info = z.getinfo(names[0])
            if info.file_size > MAX_ZIP_XML:
                return ""
            strings = _xlsx_strings(z)
            root = ElementTree.fromstring(z.read(names[0]))
            gallery = zip_gallery(z, "xl/media/")
    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError, ElementTree.ParseError):
        return ""

    rows: list[str] = []
    used = 0
    for row in root.iter():
        if _local(row.tag) != "row":
            continue
        cells: dict[int, str] = {}
        last = -1
        for cell in row:
            if _local(cell.tag) != "c":
                continue
            col = _column_index(_attr(cell, "r") or "")
            cells[col] = _xlsx_cell(cell, strings)
            last = max(last, col)
        if last < 0:
            continue
        tag = "th" if not rows else "td"
        tds = []
        for col in range(last + 1):
            value = cells.get(col, "")
            tds.append(f"<{tag}>{_esc(value)}</{tag}>")
            used += len(value)
        rows.append("<tr>" + "".join(tds) + "</tr>")
        if len(rows) >= 300 or used >= limit:
            break
    table = "<table>" + "".join(rows) + "</table>" if rows else ""
    if gallery:
        table += f'<p class="label">Images</p>{gallery}'
    return table


def _pptx_paragraph(p) -> tuple[str, str]:
    plain = "".join(t.text or "" for t in p.iter() if _local(t.tag) == "t")
    if not plain.strip():
        return "", ""
    parts = []
    for child in p.iter():
        tag = _local(child.tag)
        if tag == "t":
            parts.append(_esc(child.text or ""))
        elif tag == "br":
            parts.append("<br/>")
    inner = "".join(parts)
    ppr = _child(p, "pPr")
    bullet = ppr is not None and (_child(ppr, "buChar") is not None
                                  or _child(ppr, "buAutoNum") is not None)
    try:
        level = int(_attr(ppr, "lvl") or 0) if ppr is not None else 0
    except ValueError:
        level = 0
    if bullet:
        glyph = ("•", "◦", "▪")[min(max(level, 0), 2)]
        return plain, (f'<p class="bullet" style="margin-left:{24 + level * 20}px">'
                       f"{glyph}&#160;&#160;{inner}</p>")
    return plain, f"<p>{inner}</p>"


def _pptx_is_title(shape) -> bool:
    for el in shape.iter():
        tag = _local(el.tag)
        if tag == "ph":
            if (_attr(el, "type") or "").lower() in ("title", "ctrtitle"):
                return True
        elif tag == "cNvPr":
            if "title" in (_attr(el, "name") or "").lower():
                return True
    return False


def _pptx_slide_html(slide, index: int, media: dict[str, str] | None = None) -> str:
    title = ""
    bodies: list[str] = []
    images: list[str] = []
    if media:
        for node in slide.iter():
            if _local(node.tag) != "blip":
                continue
            rid = ""
            for el in node.iter():
                if _local(el.tag) == "rEmbed":
                    rid = _attr(el, "id") or ""
                    break
            if rid and rid in media:
                images.append(_image_tag(media[rid]))
                if len(images) >= 8:
                    break
    for shape in slide.iter():
        if _local(shape.tag) != "sp":
            continue
        body = _child(shape, "txBody")
        if body is None:
            continue
        rendered = [_pptx_paragraph(p) for p in body if _local(p.tag) == "p"]
        rendered = [(plain, html) for plain, html in rendered if html]
        if not rendered:
            continue
        if not title and _pptx_is_title(shape):
            title = rendered[0][0]
            bodies.extend(html for _plain_text, html in rendered[1:])
        else:
            bodies.extend(html for _plain_text, html in rendered)
    if not title and not bodies and not images:
        return ""
    out = [f'<p class="slide">Slide {index}</p>']
    if title:
        out.append(f"<h2>{_esc(title)}</h2>")
    out.extend(bodies)
    out.extend(images)
    return "".join(out)


def pptx_html(path: str, limit: int = MAX_READ) -> str:
    """Slide text grouped by slide, or '' when it can't be read."""
    try:
        with zipfile.ZipFile(path) as z:
            names = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                           key=lambda n: int(re.findall(r"\d+", n)[0]))
            slides: list[tuple[object, dict[str, str]]] = []
            for name in names[:80]:
                info = z.getinfo(name)
                if info.file_size > MAX_ZIP_XML:
                    continue
                slides.append((ElementTree.fromstring(z.read(name)), _part_images(z, name)))
    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError, ElementTree.ParseError):
        return ""

    parts: list[str] = []
    used = 0
    for index, (slide, media) in enumerate(slides, 1):
        piece = _pptx_slide_html(slide, index, media)
        if not piece:
            continue
        if parts:
            parts.append("<hr/>")
        parts.append(piece)
        used += len(re.sub(r"<[^>]+>", "", piece))
        if used >= limit:
            break
    return "".join(parts)


def extract_text(path: str, limit: int = MAX_READ) -> str | None:
    """Readable text of a file, or None if it isn't a type we read (or can't be opened)."""
    e = ext_of(path)
    if e in ZIP_EXTS:
        return _office_text(path, limit)
    if e not in TEXT_EXTS:
        return None
    try:
        with open(path, "rb") as f:
            raw = f.read(limit)
    except OSError:
        return None
    if b"\x00" in raw[:4096]:                                    # binary wearing a text extension
        return None
    for enc in ("utf-8-sig", "utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("cp1252", errors="replace")
