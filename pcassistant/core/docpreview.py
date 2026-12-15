"""Rich, paper-like previews for every file type Quick Look can encounter.

Office files get semantic HTML from :mod:`textextract`. Everything else is rendered here so the
preview window can always show a formatted light document instead of a dead-end "no preview"
message: prose, Markdown, HTML, source code, data, subtitles, e-mail, OpenDocument, EPUB,
archives, media, fonts and unknown binaries.

Pure stdlib (no Qt, no network), so the output stays unit-testable.
"""
from __future__ import annotations

import csv
import html as _html
import io
import json
import os
import pathlib
import posixpath
import re
import tarfile
import zipfile
from datetime import datetime
from email import message_from_string
from xml.etree import ElementTree

from .textextract import ext_of, image_data_uri, image_mime, MAX_IMAGE, zip_reader, zip_gallery

MAX_SNIPPET = 400_000
MAX_ARCHIVE_ENTRIES = 400
MAX_TABLE_ROWS = 400
MAX_TABLE_COLS = 40
MAX_CODE_LINES = 2_000
MAX_ZIP_XML = 8_000_000

MARKDOWN_EXTS = frozenset({"md", "markdown", "mdown", "mkd", "mkdn", "mdx"})
HTML_EXTS = frozenset({"html", "htm", "xhtml", "xht", "shtml"})
CSV_EXTS = frozenset({"csv", "tsv"})
JSON_EXTS = frozenset({"json", "jsonl", "ndjson", "geojson", "jsonc"})
XML_EXTS = frozenset({"xml", "xsl", "xslt", "xsd", "plist", "resx", "svg"})
SUBTITLE_EXTS = frozenset({"srt", "vtt", "lrc"})
CODE_EXTS = frozenset({
    "py", "pyw", "pyi", "js", "jsx", "mjs", "cjs", "ts", "tsx", "css", "scss", "sass", "less",
    "java", "kt", "kts", "c", "h", "cpp", "cxx", "hpp", "hxx", "cc", "cs", "go", "rs", "rb",
    "php", "sql", "sh", "bash", "zsh", "fish", "bat", "cmd", "ps1", "psm1", "psd1", "lua",
    "swift", "tex", "latex", "vb", "vbs", "asm", "s", "m", "mm", "dart", "scala", "clj",
    "cljs", "ex", "exs", "erl", "hrl", "fs", "fsx", "jl", "nim", "zig", "sol", "vue", "svelte",
    "astro", "graphql", "gql", "proto", "thrift", "log", "diff", "patch", "dockerfile",
    "makefile", "cmake", "mk", "gradle", "groovy", "r", "rmd", "pl", "pm", "tcl", "awk",
    "sed", "v", "vh", "sv", "vhd", "vhdl", "asm", "nasm", "wat", "wasm",
})
CONFIG_EXTS = frozenset({
    "yml", "yaml", "toml", "ini", "cfg", "conf", "env", "properties", "editorconfig",
    "gitconfig", "gitignore", "gitattributes", "npmrc", "yarnrc", "nvmrc", "prettierrc",
    "eslintrc", "babelrc", "lock", "manifest", "inf", "reg", "desktop", "url", "service",
    "socket", "timer", "rules", "plist",
})
RTF_EXTS = frozenset({"rtf"})
ODF_EXTS = frozenset({"odt", "ods", "odp", "ott", "ots", "otp"})
ARCHIVE_EXTS = frozenset({
    "zip", "jar", "war", "ear", "whl", "egg", "apk", "ipa", "nupkg", "vsix", "xpi", "crx",
    "tar", "tgz", "tbz2", "txz", "gz", "bz2", "xz", "7z", "rar", "cab", "iso", "dmg",
})
AUDIO_EXTS = frozenset({
    "mp3", "wav", "flac", "aac", "ogg", "oga", "m4a", "wma", "opus", "aiff", "aif", "mid",
    "midi", "amr", "ac3", "ape", "mka",
})
VIDEO_EXTS = frozenset({
    "mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v", "mpg", "mpeg", "3gp", "3g2",
    "ts", "m2ts", "ogv", "rm", "rmvb", "asf", "vob",
})
MEDIA_EXTS = AUDIO_EXTS | VIDEO_EXTS
FONT_EXTS = frozenset({"ttf", "otf", "ttc", "woff", "woff2", "eot", "fon", "fnt", "pfb"})
LEGACY_OFFICE_EXTS = frozenset({"doc", "xls", "ppt", "pps", "dot", "xlt", "pot"})

TYPE_LABELS = {
    "exe": "Windows application",
    "dll": "Windows library",
    "msi": "Windows installer",
    "sys": "Windows system driver",
    "com": "DOS application",
    "scr": "Windows screen saver",
    "ocx": "ActiveX control",
    "cpl": "Control panel item",
    "drv": "Device driver",
    "so": "Shared library",
    "dylib": "macOS library",
    "doc": "Legacy Word document",
    "dot": "Legacy Word template",
    "xls": "Legacy Excel workbook",
    "xlt": "Legacy Excel template",
    "ppt": "Legacy PowerPoint presentation",
    "pps": "Legacy PowerPoint show",
    "pot": "Legacy PowerPoint template",
    "7z": "7-Zip archive",
    "rar": "RAR archive",
    "cab": "Windows cabinet archive",
    "iso": "Disc image",
    "dmg": "macOS disk image",
    "apk": "Android package",
    "ipa": "iOS app package",
    "nupkg": "NuGet package",
    "vsix": "Visual Studio extension",
    "crx": "Chrome extension",
    "xpi": "Firefox extension",
    "whl": "Python wheel",
    "jar": "Java archive",
}

_LANGUAGE_LABELS = {
    "py": "Python source", "pyw": "Python source", "pyi": "Python stub",
    "js": "JavaScript source", "jsx": "JavaScript source", "mjs": "JavaScript module",
    "cjs": "JavaScript module", "ts": "TypeScript source", "tsx": "TypeScript source",
    "css": "Stylesheet", "scss": "Sass stylesheet", "sass": "Sass stylesheet",
    "less": "Less stylesheet", "html": "HTML document", "htm": "HTML document",
    "java": "Java source", "kt": "Kotlin source", "kts": "Kotlin script",
    "c": "C source", "h": "C header", "cpp": "C++ source", "cxx": "C++ source",
    "hpp": "C++ header", "cc": "C++ source", "cs": "C# source", "go": "Go source",
    "rs": "Rust source", "rb": "Ruby source", "php": "PHP source", "sql": "SQL script",
    "sh": "Shell script", "bash": "Shell script", "zsh": "Shell script",
    "bat": "Batch script", "cmd": "Batch script", "ps1": "PowerShell script",
    "lua": "Lua source", "swift": "Swift source", "tex": "LaTeX document",
    "latex": "LaTeX document", "log": "Log file", "diff": "Patch", "patch": "Patch",
    "json": "JSON document", "jsonl": "JSON Lines", "ndjson": "JSON Lines",
    "xml": "XML document", "yml": "YAML document", "yaml": "YAML document",
    "toml": "TOML document", "ini": "Configuration file", "cfg": "Configuration file",
    "conf": "Configuration file", "env": "Environment file", "md": "Markdown document",
    "markdown": "Markdown document", "csv": "CSV table", "tsv": "TSV table",
    "srt": "Subtitle file", "vtt": "Subtitle file", "lrc": "Lyrics file",
    "rtf": "Rich text document", "ipynb": "Jupyter notebook", "eml": "E-mail message",
}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _attr(el, name: str) -> str | None:
    for key, value in el.attrib.items():
        if _local(key) == name:
            return value
    return None


def _int_attr(el, name: str, default: int = 0) -> int:
    try:
        return int(_attr(el, name) or default)
    except (TypeError, ValueError):
        return default


def esc(text: str) -> str:
    return _html.escape(text, quote=False)


def _stem(path: str) -> str:
    name = os.path.basename(path.rstrip("\\/")) or path
    stem, _ext = os.path.splitext(name)
    return stem or name


def _title_block(path: str, subtitle: str = "") -> str:
    out = f'<h1 class="title">{esc(_stem(path))}</h1>'
    if subtitle:
        out += f'<p class="subtitle">{esc(subtitle)}</p>'
    return out


def _kv_table(rows: list[tuple[str, str]]) -> str:
    body = "".join(f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>" for k, v in rows if v)
    return f'<table class="kv">{body}</table>' if body else ""


def _table_html(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    out = ["<table>"]
    for index, row in enumerate(rows):
        tag = "th" if index == 0 else "td"
        out.append("<tr>" + "".join(f"<{tag}>{esc(cell)}</{tag}>" for cell in row) + "</tr>")
    out.append("</table>")
    return "".join(out)


# ------------------------------------------------------------------ plain prose / Markdown / HTML

def local_image_reader(base_dir: str):
    """Resolve a relative picture path to a data: URI, reading it from the same folder as the doc.

    Only relative paths that stay inside ``base_dir`` are followed, so a preview cannot reach past
    the document's own folder.
    """
    root = os.path.normpath(base_dir or ".")
    cache: dict[str, str] = {}

    def read(src: str) -> str:
        key = (src or "").split("#")[0].split("?")[0].strip()
        if key in cache:
            return cache[key]
        uri = ""
        if key and not re.match(r"^[a-z][a-z0-9+.-]*:", key, re.I) and not key.startswith(("/", "\\")):
            candidate = os.path.normpath(os.path.join(root, key.replace("/", os.sep)))
            if candidate == root or candidate.startswith(root + os.sep):
                try:
                    with open(candidate, "rb") as handle:
                        data = handle.read(MAX_IMAGE + 1)
                except OSError:
                    data = b""
                if data:
                    uri = image_data_uri(candidate, data)
        cache[key] = uri
        return uri

    return read


def _is_heading(line: str, next_blank: bool) -> bool:
    value = line.strip()
    if not value or len(value) > 80:
        return False
    if value.endswith((".", "!", "?", ",", ";", ":")):
        return False
    if value.isupper() and len(value) >= 3:
        return True
    words = value.split()
    if next_blank and 2 <= len(words) <= 10:
        return all(w[:1].isupper() for w in words if w[:1].isalpha())
    return False


def _join_paragraph(lines: list[str]) -> str:
    out = [esc(lines[0])]
    for prev, current in zip(lines, lines[1:]):
        if prev.endswith((".", "!", "?", ":", ";")) or len(prev.strip()) < 40:
            out.append("<br/>" + esc(current))
        else:
            out.append(" " + esc(current))
    return "".join(out)


def _prose_html(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        if re.match(r"^[-*•]\s+", stripped):
            items = []
            while i < n and re.match(r"^[-*•]\s+", lines[i].strip()):
                items.append(re.sub(r"^[-*•]\s+", "", lines[i].strip()))
                i += 1
            out.append("<ul>" + "".join(f"<li>{esc(x)}</li>" for x in items) + "</ul>")
            continue
        if re.match(r"^\d+[.)]\s+", stripped):
            items = []
            while i < n and re.match(r"^\d+[.)]\s+", lines[i].strip()):
                items.append(re.sub(r"^\d+[.)]\s+", "", lines[i].strip()))
                i += 1
            out.append("<ol>" + "".join(f"<li>{esc(x)}</li>" for x in items) + "</ol>")
            continue
        next_blank = i + 1 >= n or not lines[i + 1].strip()
        if _is_heading(lines[i], next_blank):
            out.append(f"<h2>{esc(stripped)}</h2>")
            i += 1
            continue
        if stripped.endswith(":") and len(stripped) <= 60:
            out.append(f'<p class="label">{esc(stripped)}</p>')
            i += 1
            continue
        para = [stripped]
        i += 1
        while i < n and lines[i].strip():
            nxt = lines[i].strip()
            if (re.match(r"^[-*•]\s+", nxt) or re.match(r"^\d+[.)]\s+", nxt)
                    or (nxt.endswith(":") and len(nxt) <= 60)):
                break
            para.append(nxt)
            i += 1
        out.append("<p>" + _join_paragraph(para) + "</p>")
    return "".join(out)


_IMAGE_MD = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_LINK_MD = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_CODE_MD = re.compile(r"`([^`]+)`")
_BOLD_MD = re.compile(r"(\*\*|__)(.+?)\1")
_ITALIC_MD = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")


def _md_image(m, resolve) -> str:
    """An inline markdown image -> a data: URI of a local picture, or the alt text."""
    alt, src = m.group(1), (m.group(2) or "").strip()
    uri = resolve(src) if callable(resolve) else (resolve or {}).get(src, "")
    if not uri:
        return f"<em>{alt}</em>"
    return f'<img class="doc-img" alt="{alt}" src="{uri}"/>'


def _md_inline(text: str, images: object = None) -> str:
    value = esc(text)
    if images is None:
        value = _IMAGE_MD.sub(lambda m: f"<em>{m.group(1)}</em>", value)
    else:
        value = _IMAGE_MD.sub(lambda m: _md_image(m, images), value)
    value = _LINK_MD.sub(lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', value)
    value = _CODE_MD.sub(lambda m: f"<code>{m.group(1)}</code>", value)
    value = _BOLD_MD.sub(lambda m: f"<b>{m.group(2)}</b>", value)
    value = _ITALIC_MD.sub(lambda m: f"<i>{m.group(1)}</i>", value)
    return value


def _md_table(lines: list[str], start: int) -> tuple[str, int]:
    header = [c.strip() for c in lines[start].strip().strip("|").split("|")][:MAX_TABLE_COLS]
    rows = [header]
    i = start + 2
    while i < len(lines) and "|" in lines[i] and lines[i].strip():
        rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")][:MAX_TABLE_COLS])
        i += 1
        if len(rows) >= MAX_TABLE_ROWS:
            break
    return _table_html(rows), i


def _markdown_html(text: str, *, fallback_title: str = "", images: dict | None = None) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i, n = 0, len(lines)
    saw_title = False
    while i < n:
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        fence = re.match(r"^```([\w+-]*)", stripped)
        if fence:
            i += 1
            code = []
            while i < n and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            out.append(f'<pre class="code">{esc(chr(10).join(code))}</pre>')
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            body = _md_inline(heading.group(2).strip(), images)
            if level == 1 and not saw_title:
                out.append(f'<h1 class="title">{body}</h1>')
                saw_title = True
            else:
                tag = f"h{min(level, 5)}"
                out.append(f"<{tag}>{body}</{tag}>")
            i += 1
            continue
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            out.append("<hr/>")
            i += 1
            continue
        if stripped.startswith(">"):
            quote = []
            while i < n and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            out.append(f'<p class="quote">{_md_inline(" ".join(quote), images)}</p>')
            continue
        if "|" in stripped and i + 1 < n and re.match(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", lines[i + 1]):
            table, i = _md_table(lines, i)
            out.append(table)
            continue
        if re.match(r"^[-*+]\s+", stripped):
            items = []
            while i < n and re.match(r"^[-*+]\s+", lines[i].strip()):
                items.append(_md_inline(re.sub(r"^[-*+]\s+", "", lines[i].strip()), images))
                i += 1
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            continue
        if re.match(r"^\d+[.)]\s+", stripped):
            items = []
            while i < n and re.match(r"^\d+[.)]\s+", lines[i].strip()):
                items.append(_md_inline(re.sub(r"^\d+[.)]\s+", "", lines[i].strip()), images))
                i += 1
            out.append("<ol>" + "".join(f"<li>{x}</li>" for x in items) + "</ol>")
            continue
        para = [stripped]
        i += 1
        while i < n and lines[i].strip():
            nxt = lines[i].strip()
            if (re.match(r"^(#{1,6})\s+", nxt) or re.match(r"^```", nxt)
                    or re.match(r"^[-*+]\s+", nxt) or re.match(r"^\d+[.)]\s+", nxt)
                    or nxt.startswith(">")):
                break
            para.append(nxt)
            i += 1
        out.append("<p>" + _md_inline(" ".join(para), images) + "</p>")
    result = "".join(out)
    if not saw_title and fallback_title:
        result = f'<h1 class="title">{esc(fallback_title)}</h1>' + result
    return result


def _clean_style(match: re.Match) -> str:
    style = match.group(1)
    style = re.sub(r"(?:^|;)\s*(?:color|background|background-color)\s*:[^;]*", "", style, flags=re.I)
    return f' style="{style}"' if style.strip(" ;") else ""


_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.I)
_SRC_RE = re.compile(r"\bsrc=[\x22\x27](.*?)[\x22\x27]", re.I)
_ALT_RE = re.compile(r"\balt=[\x22\x27](.*?)[\x22\x27]", re.I)


def _keep_image(tag: str, images) -> str:
    """Inline one local <img> as a data: URI of a picture; drop it when it cannot be read."""
    sm = _SRC_RE.search(tag)
    src = (sm.group(1) or "").split("#")[0].split("?")[0].strip() if sm else ""
    uri = images(src) if callable(images) else (images or {}).get(src, "") if images is not None else ""
    if not uri:
        return ""
    am = _ALT_RE.search(tag)
    return f'<img class="doc-img" alt="{esc(am.group(1)) if am else ""}" src="{uri}"/>'


def _html_body(text: str, *, fallback_title: str = "", images: dict | None = None, keep_images: bool = False) -> str:
    value = re.sub(r"<!--.*?-->", "", text, flags=re.S | re.I)
    value = re.sub(r"<script\b.*?</script>", "", value, flags=re.S | re.I)
    value = re.sub(r"<style\b.*?</style>", "", value, flags=re.S | re.I)
    value = re.sub(r"<head\b.*?</head>", "", value, flags=re.S | re.I)
    title_match = re.search(r"<title[^>]*>(.*?)</title>", text, flags=re.S | re.I)
    title = _html.unescape(re.sub(r"<[^>]+>", "", title_match.group(1)).strip()) if title_match else ""
    body = re.search(r"<body[^>]*>(.*?)</body>", value, flags=re.S | re.I)
    if body:
        value = body.group(1)
    if keep_images:
        value = re.sub(r"<img\b[^>]*>", lambda m: _keep_image(m.group(0), images), value, flags=re.I)
    if not keep_images:
        value = re.sub(r"<img[^>]*alt=[\"']([^\"']*)[\"'][^>]*>",
                       lambda m: f"<em>{esc(m.group(1))}</em>", value, flags=re.I)
    if not keep_images:
        value = re.sub(r"<img[^>]*>", "", value, flags=re.I)
    value = re.sub(r"<(iframe|object|embed|video|audio|canvas|svg|form|input|button)\b.*?</\1>",
                   "", value, flags=re.S | re.I)
    value = re.sub(r"<(iframe|object|embed|video|audio|canvas|svg|form|input|button)\b[^>]*/?>",
                   "", value, flags=re.I)
    value = re.sub(r"\son\w+=\"[^\"]*\"", "", value, flags=re.I)
    value = re.sub(r"\son\w+='[^']*'", "", value, flags=re.I)
    value = re.sub(r"href=[\"']javascript:[^\"']*[\"']", 'href="#"', value, flags=re.I)
    value = re.sub(r"\sstyle=\"([^\"]*)\"", _clean_style, value, flags=re.I)
    heading = f'<h1 class="title">{esc(title or fallback_title)}</h1>' if (title or fallback_title) else ""
    first = re.match(r"\s*<h1[^>]*>(.*?)</h1>", value, flags=re.S | re.I)
    if first and title:
        first_text = _html.unescape(re.sub(r"<[^>]+>", "", first.group(1))).strip()
        if first_text.casefold() == title.casefold():
            heading = ""                                # the page already starts with its title
    return heading + value.strip()


# ------------------------------------------------------------------ data formats

def _delimited_html(text: str, delimiter: str) -> str:
    rows: list[list[str]] = []
    try:
        for index, row in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter)):
            if index >= MAX_TABLE_ROWS:
                break
            rows.append([cell.strip() for cell in row[:MAX_TABLE_COLS]])
    except csv.Error:
        return ""
    return _table_html(rows)


def _pretty_json(text: str) -> str:
    try:
        return json.dumps(json.loads(text), indent=2, ensure_ascii=False)
    except (json.JSONDecodeError, ValueError):
        pass
    lines = [line for line in text.splitlines() if line.strip()]
    try:
        objects = [json.loads(line) for line in lines[:500]]
        return "\n".join(json.dumps(obj, ensure_ascii=False) for obj in objects)
    except (json.JSONDecodeError, ValueError):
        return text


def _pretty_xml(text: str) -> str:
    try:
        root = ElementTree.fromstring(text)
        ElementTree.indent(root, space="  ")
        return ElementTree.tostring(root, encoding="unicode")
    except ElementTree.ParseError:
        return text


def _subtitles_html(text: str) -> str:
    out = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        index = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if index is None:
            out.append(f"<p>{esc(' '.join(lines))}</p>")
        else:
            out.append(f'<p class="subtitle">{esc(lines[index].strip())}</p>')
            out.append(f"<p>{esc(' '.join(lines[index + 1:]))}</p>")
    return "".join(out)


def _ipynb_html(text: str, images: dict | None = None) -> str:
    try:
        notebook = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return ""
    out = []
    for cell in notebook.get("cells", [])[:200]:
        source = "".join(cell.get("source", []))
        ctype = cell.get("cell_type")
        if ctype == "markdown":
            out.append(_markdown_html(source, images=images))
        elif ctype == "code":
            out.append(f'<pre class="code">{esc(source)}</pre>')
            for output in cell.get("outputs", []):
                chunk = "".join(output.get("text", []))
                if chunk.strip():
                    out.append(f'<pre class="output">{esc(chunk)}</pre>')
        elif source.strip():
            out.append(f"<pre>{esc(source)}</pre>")
    return "".join(out)


def _email_html(text: str) -> str:
    try:
        msg = message_from_string(text)
    except Exception:
        return ""
    subject = msg.get("Subject", "")
    headers = _kv_table([
        ("From", msg.get("From", "")),
        ("To", msg.get("To", "")),
        ("Date", msg.get("Date", "")),
        ("Subject", subject),
    ])
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True) or b""
                body = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                break
    else:
        payload = msg.get_payload(decode=True) or b""
        body = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    title = f'<h1 class="title">{esc(subject or "E-mail message")}</h1>'
    return title + headers + "<hr/>" + _prose_html(body)


def _unfold(text: str) -> list[str]:
    """iCalendar/vCard logical lines: a line starting with a space continues the one before."""
    out: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and out:
            out[-1] += raw[1:]
        else:
            out.append(raw)
    return out


def _vcard_html(text: str) -> str:
    """One card per entry: name, organisation, contact details, note."""
    cards, cur = [], {}
    for line in _unfold(text):
        if line.upper().startswith("BEGIN:VCARD"):
            cur = {}
        elif line.upper().startswith("END:VCARD"):
            if cur:
                cards.append(cur)
        elif ":" in line:
            key, value = line.split(":", 1)
            cur.setdefault(key.split(";")[0].upper(), value.replace("\\n", "\n"))
    if not cards:
        return ""
    out = []
    for c in cards:
        name = c.get("FN") or " ".join(x for x in (c.get("N", "").replace(";", " ").split()) if x)
        rows = [("Name", name or "(no name)"), ("Organization", c.get("ORG", "")),
                ("Title", c.get("TITLE", "")), ("Phone", c.get("TEL", "")),
                ("Email", c.get("EMAIL", "")), ("Website", c.get("URL", "")),
                ("Address", c.get("ADR", "").replace(";", " ").strip()), ("Note", c.get("NOTE", ""))]
        out.append(_kv_table([(k, v) for k, v in rows if v]))
    return (_title_block("contacts.vcf", f"{len(cards)} card{'s' if len(cards) != 1 else ''}")
            + "".join(out))


def _ics_html(text: str) -> str:
    """Every event with its start/end, where and what it is about."""
    events, cur = [], None
    for line in _unfold(text):
        up = line.upper()
        if up.startswith("BEGIN:VEVENT"):
            cur = {}
        elif up.startswith("END:VEVENT"):
            if cur is not None:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            key, value = line.split(":", 1)
            cur[key.split(";")[0].upper()] = value
    if not events:
        return ""
    def when(ev):
        def fmt(raw):
            raw = raw.strip().rstrip("Z")
            for pattern in ("%Y%m%dT%H%M%S", "%Y%m%d"):
                try:
                    return datetime.strptime(raw, pattern).strftime("%d %b %Y %H:%M").replace(" 00:00", "")
                except ValueError:
                    continue
            return raw
        start = fmt(ev.get("DTSTART", ""))
        end = fmt(ev.get("DTEND", ""))
        return f"{start} – {end}" if end else start
    rows = [[e.get("SUMMARY", "(no title)"), when(e), e.get("LOCATION", "")] for e in events]
    return (_title_block("calendar.ics", f"{len(events)} event{'s' if len(events) != 1 else ''}")
            + _table_html(rows))


def sqlite_html(path: str, limit: int) -> str:
    """Open a SQLite database read-only and show its tables with a few rows each."""
    import sqlite3
    uri = pathlib.Path(path).resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=1)
    except Exception:
        return ""
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        if not names:
            return ""
        out = [_title_block(path, f"{len(names)} table{'s' if len(names) != 1 else ''}")]
        for name in names[:6]:
            count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            cursor = conn.execute(f'SELECT * FROM "{name}" LIMIT 5')
            cols = [d[0] for d in cursor.description or []]
            rows = [["" if v is None else str(v)[:60] for v in row] for row in cursor.fetchall()]
            out.append(f'<h2>{esc(name)} <span class="meta">{count} rows</span></h2>')
            out.append(_table_html([cols] + rows) if rows else "<p>(empty)</p>")
            if count > 5:
                out.append(f'<p class="meta">first 5 of {count} rows</p>')
        return "".join(out)
    except Exception:
        return ""
    finally:
        conn.close()


# ------------------------------------------------------------------ code / config / RTF


def _rtf_strip_groups(raw: str, names: tuple[str, ...]) -> str:
    """Drop destination groups such as ``{\\fonttbl ...}`` including their nested braces."""
    out: list[str] = []
    i, n = 0, len(raw)
    while i < n:
        if raw[i] == "{":
            j = i + 1
            while j < n and raw[j] == " ":
                j += 1
            if j < n and raw[j] == "\\":
                k = j + 1
                while k < n and raw[k].isalpha():
                    k += 1
                if raw[j + 1:k] in names:
                    depth, m = 0, i
                    while m < n:
                        if raw[m] == "{":
                            depth += 1
                        elif raw[m] == "}":
                            depth -= 1
                            if depth == 0:
                                break
                        m += 1
                    i = m + 1
                    continue
        out.append(raw[i])
        i += 1
    return "".join(out)


def _rtf_to_text(raw: str) -> str:
    value = _rtf_strip_groups(raw, ("fonttbl", "colortbl", "stylesheet", "info", "pict",
                                    "header", "footer", "footnote", "object", "themedata",
                                    "datastore", "latentstyles"))
    value = re.sub(r"\{\\\*[^{}]*\}", "", value)
    value = value.replace(r"\par", "\n").replace(r"\line", "\n").replace(r"\tab", "\t")
    value = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m.group(1)) % 65536), value)
    value = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), value)
    value = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", value)
    value = value.replace(r"\{", "{").replace(r"\}", "}").replace(r"\\", "\\")
    value = re.sub(r"[{}]", "", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def rtf_html(path: str, limit: int = MAX_SNIPPET) -> str:
    try:
        with open(path, "rb") as handle:
            raw = handle.read(min(limit * 2, 4_000_000))
    except OSError:
        return ""
    text = _rtf_to_text(raw.decode("latin-1", errors="replace"))
    if not text.strip():
        return ""
    return _title_block(path, "Rich text document") + _prose_html(text[:limit])


# ------------------------------------------------------------------ OpenDocument / EPUB

def _odf_text(el) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def _odf_table(table, out: list[str], used: list[int], limit: int) -> None:
    rows: list[list[str]] = []
    for row in table:
        if _local(row.tag) != "table-row":
            continue
        cells: list[str] = []
        for cell in row:
            if _local(cell.tag) not in ("table-cell", "covered-table-cell"):
                continue
            text = " ".join(_odf_text(p) for p in cell if _local(p.tag) in ("p", "h")).strip()
            repeat = min(max(_int_attr(cell, "number-columns-repeated", 1), 1),
                         max(1, MAX_TABLE_COLS - len(cells)))
            cells.extend([text] * repeat)
            used[0] += len(text) * repeat
        if not cells or all(not cell for cell in cells):
            continue
        repeat = min(max(_int_attr(row, "number-rows-repeated", 1), 1), 50)
        for _ in range(repeat):
            rows.append(cells)
            if len(rows) >= MAX_TABLE_ROWS:
                break
        if len(rows) >= MAX_TABLE_ROWS or used[0] >= limit:
            break
    if rows:
        out.append(_table_html(rows))


def _odt_blocks(el, out: list[str], used: list[int], limit: int, images: dict | None = None) -> None:
    for child in el:
        tag = _local(child.tag)
        if tag == "h":
            text = _odf_text(child)
            if text:
                level = min(max(_int_attr(child, "outline-level", 1), 1), 5)
                out.append(f"<h{level + 1}>{esc(text)}</h{level + 1}>")
                used[0] += len(text)
        elif tag == "p":
            text = _odf_text(child)
            if text:
                out.append(f"<p>{esc(text)}</p>")
                used[0] += len(text)
        elif tag == "image":
            uri = (images or {}).get(_attr(child, "href") or "", "")
            if uri:
                out.append(_image_tag(uri))
        elif tag == "table":
            _odf_table(child, out, used, limit)
        elif tag == "list":
            out.append("<ul>")
            for item in child:
                if _local(item.tag) != "list-item":
                    continue
                text = " ".join(_odf_text(p) for p in item if _local(p.tag) == "p").strip()
                if text:
                    out.append(f"<li>{esc(text)}</li>")
                    used[0] += len(text)
            out.append("</ul>")
        elif tag in ("section", "frame", "text-box", "list-item"):
            _odt_blocks(child, out, used, limit, images)
        elif len(child):
            # office:body / office:text / text:section wrappers and any other container.
            _odt_blocks(child, out, used, limit, images)
        if used[0] >= limit:
            return


def _ods_html(root, limit: int) -> str:
    out: list[str] = []
    used = [0]
    for table in root.iter():
        if _local(table.tag) != "table":
            continue
        name = _attr(table, "name") or "Sheet"
        rows: list[list[str]] = []
        for row in table:
            if _local(row.tag) != "table-row":
                continue
            cells: list[str] = []
            for cell in row:
                if _local(cell.tag) not in ("table-cell", "covered-table-cell"):
                    continue
                text = " ".join(_odf_text(p) for p in cell if _local(p.tag) == "p").strip()
                repeat = min(max(_int_attr(cell, "number-columns-repeated", 1), 1),
                             max(1, MAX_TABLE_COLS - len(cells)))
                cells.extend([text] * repeat)
                used[0] += len(text) * repeat
            if cells and any(cells):
                rows.append(cells)
            if len(rows) >= MAX_TABLE_ROWS or used[0] >= limit:
                break
        if rows:
            out.append(f"<h2>{esc(name)}</h2>")
            out.append(_table_html(rows))
        if used[0] >= limit:
            break
    return "".join(out)


def _odp_html(root, limit: int, images: dict | None = None) -> str:
    out: list[str] = []
    used = [0]
    index = 0
    for page in root.iter():
        if _local(page.tag) != "page":
            continue
        index += 1
        title = _attr(page, "name") or f"Slide {index}"
        out.append(f'<p class="slide">Slide {index}</p>')
        out.append(f"<h2>{esc(title)}</h2>")
        for node in page.iter():
            if _local(node.tag) == "image":
                uri = (images or {}).get(_attr(node, "href") or "", "")
                if uri:
                    out.append(_image_tag(uri))
        for paragraph in page.iter():
            if _local(paragraph.tag) not in ("p", "h"):
                continue
            text = _odf_text(paragraph)
            if text and text != title:
                out.append(f"<p>{esc(text)}</p>")
                used[0] += len(text)
        if used[0] >= limit:
            break
    return "".join(out)


def odf_html(path: str, limit: int = MAX_SNIPPET) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo("content.xml")
            if info.file_size > MAX_ZIP_XML:
                return ""
            data = archive.read("content.xml")
            read = zip_reader(archive)
            gallery = zip_gallery(archive, "Pictures/")
    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError):
        return ""
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return ""
    ext = ext_of(path)
    if ext in ("ods", "ots"):
        table = _ods_html(root, limit)
        return table + (f'<p class="label">Images</p>{gallery}' if gallery else "")
    if ext in ("odp", "otp"):
        return _odp_html(root, limit, read)
    out: list[str] = []
    _odt_blocks(root, out, [0], limit, read)
    return "".join(out)


def _epub_images(archive, doc_name: str):
    """A resolver for one EPUB document: picture hrefs are relative to that document's folder."""
    reader = zip_reader(archive)
    folder = posixpath.dirname(doc_name)

    def resolve(src: str) -> str:
        key = (src or "").split("#")[0].split("?")[0].strip()
        if not key or re.match(r"^[a-z][a-z0-9+.-]*:", key, re.I) or re.match(r"^(https?|//)", key, re.I):
            return ""
        target = posixpath.normpath(posixpath.join(folder, key)) if folder else posixpath.normpath(key)
        return reader(target)

    return resolve


def epub_html(path: str, limit: int = MAX_SNIPPET) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            documents = sorted(
                name for name in names
                if name.lower().endswith((".xhtml", ".html", ".htm"))
            )[:60]
            out: list[str] = []
            used = 0
            for name in documents:
                info = archive.getinfo(name)
                if info.file_size > MAX_ZIP_XML:
                    continue
                raw = archive.read(name).decode("utf-8", errors="replace")
                body = _html_body(raw, keep_images=True, images=_epub_images(archive, name))
                if body.strip():
                    if out:
                        out.append("<hr/>")
                    out.append(body)
                    used += len(body)
                if used >= limit:
                    break
            return "".join(out)
    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError):
        return ""


# ------------------------------------------------------------------ archives

def _archive_rows(path: str) -> tuple[list[tuple[str, int, bool]], str]:
    ext = ext_of(path)
    rows: list[tuple[str, int, bool]] = []
    if ext in ("zip", "jar", "war", "ear", "whl", "egg", "apk", "ipa", "nupkg", "vsix",
               "xpi", "crx", "epub", "docx", "xlsx", "pptx"):
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist()[:MAX_ARCHIVE_ENTRIES]:
                rows.append((info.filename, info.file_size, info.is_dir()))
        return rows, "ZIP archive"
    if ext in ("tar", "tgz", "tbz2", "txz", "gz", "bz2", "xz"):
        try:
            with tarfile.open(path) as archive:
                for member in archive.getmembers()[:MAX_ARCHIVE_ENTRIES]:
                    rows.append((member.name, member.size, member.isdir()))
            return rows, "Tar archive"
        except (tarfile.TarError, OSError):
            pass
    return rows, ""


def archive_html(path: str, limit: int = MAX_SNIPPET) -> str:
    try:
        rows, kind = _archive_rows(path)
    except (OSError, zipfile.BadZipFile, RuntimeError, tarfile.TarError):
        return ""
    if not rows:
        return ""
    title = _title_block(path, kind)
    total = sum(size for _name, size, is_dir in rows if not is_dir)
    from .preview import human_size
    subtitle = f'<p class="subtitle">{len(rows)} entries · {human_size(total)} uncompressed</p>'
    body = "".join(
        f'<tr><td>{esc(name)}{"/" if is_dir else ""}</td>'
        f'<td>{"" if is_dir else esc(human_size(size))}</td></tr>'
        for name, size, is_dir in rows
    )
    table = ('<table class="files"><tr><th>Name</th><th>Size</th></tr>'
             + body + "</table>")
    return title + subtitle + table


# ------------------------------------------------------------------ media / fonts / binaries

def media_html(path: str, meta: list[str], limit: int = MAX_SNIPPET) -> str:
    ext = ext_of(path)
    kind = "Audio" if ext in AUDIO_EXTS else "Video"
    glyph = "♪" if kind == "Audio" else "▶"
    title = _title_block(path, f"{kind} file")
    info = _kv_table([
        ("Type", f"{ext.upper()} {kind.lower()}"),
        ("Size", meta[1] if len(meta) > 1 else ""),
        ("Modified", meta[2] if len(meta) > 2 else ""),
    ])
    art = (f'<p style="text-align:center;font-size:56px;color:#1a5fb4;'
           f'margin-top:18px;margin-bottom:10px;">{glyph}</p>')
    note = ('<p class="note" style="text-align:center;">'
            f'Press Enter to open this {kind.lower()} file in your player.</p>')
    return title + info + art + note


def font_html(path: str, meta: list[str], limit: int = MAX_SNIPPET) -> str:
    ext = ext_of(path)
    title = _title_block(path, "Font file")
    info = _kv_table([
        ("Type", f"{ext.upper()} font"),
        ("Size", meta[1] if len(meta) > 1 else ""),
        ("Modified", meta[2] if len(meta) > 2 else ""),
    ])
    sample = ('<p style="font-size:30px;margin-top:18px;">'
              'The quick brown fox jumps over the lazy dog</p>'
              '<p style="font-size:20px;">ABCDEFGHIJKLMNOPQRSTUVWXYZ</p>'
              '<p style="font-size:20px;">abcdefghijklmnopqrstuvwxyz 0123456789</p>'
              '<p style="font-size:16px;">!&quot;#$%&amp;\'()*+,-./:;&lt;=&gt;?@[\\]^_`{|}~</p>')
    return title + info + sample


def _printable_runs(data: bytes, min_len: int = 4) -> list[str]:
    runs: list[str] = []
    current: list[str] = []
    for byte in data:
        if 32 <= byte < 127 or byte in (9, 10, 13):
            current.append(chr(byte))
        else:
            if len(current) >= min_len:
                runs.append("".join(current).strip())
            current = []
    if len(current) >= min_len:
        runs.append("".join(current).strip())
    return [run for run in runs if run]


def _utf16_runs(data: bytes, min_len: int = 4) -> list[str]:
    runs: list[str] = []
    current: list[str] = []
    i = 0
    while i + 1 < len(data):
        low, high = data[i], data[i + 1]
        if high == 0 and (32 <= low < 127 or low in (9, 10, 13)):
            current.append(chr(low))
            i += 2
        else:
            if len(current) >= min_len:
                runs.append("".join(current).strip())
            current = []
            i += 1
    if len(current) >= min_len:
        runs.append("".join(current).strip())
    return [run for run in runs if run]


def _hex_dump(data: bytes, limit: int = 512) -> str:
    lines = []
    for offset in range(0, min(len(data), limit), 16):
        chunk = data[offset:offset + 16]
        hex_part = " ".join(f"{byte:02x}" for byte in chunk)
        ascii_part = "".join(chr(byte) if 32 <= byte < 127 else "." for byte in chunk)
        lines.append(f"{offset:08x}  {hex_part:<47}  {ascii_part}")
    return "\n".join(lines)


def binary_html(path: str, meta: list[str], limit: int = MAX_SNIPPET) -> str:
    ext = ext_of(path)
    label = TYPE_LABELS.get(ext, f"{ext.upper()} file" if ext else "Binary file")
    title = _title_block(path, label)
    info = _kv_table([
        ("File", os.path.basename(path)),
        ("Type", label),
        ("Size", meta[1] if len(meta) > 1 else ""),
        ("Modified", meta[2] if len(meta) > 2 else ""),
    ])
    try:
        with open(path, "rb") as handle:
            raw = handle.read(min(limit, 65_536))
    except OSError:
        raw = b""
    out = [title, info]
    if raw:
        out.append("<h2>Hex preview</h2>")
        out.append(f'<pre class="hex">{esc(_hex_dump(raw))}</pre>')
        strings = _printable_runs(raw) + _utf16_runs(raw)
        strings = list(dict.fromkeys(run for run in strings if len(run) >= 4))[:200]
        if strings:
            out.append("<h2>Readable text</h2>")
            out.append(f'<pre class="strings">{esc(chr(10).join(strings))}</pre>')
    return "".join(out)


def empty_html(path: str, meta: list[str]) -> str:
    title = _title_block(path, "Empty file")
    info = _kv_table([
        ("Size", meta[1] if len(meta) > 1 else "0 B"),
        ("Modified", meta[2] if len(meta) > 2 else ""),
    ])
    return title + info + '<p class="note">This file has no content to preview.</p>'


# ------------------------------------------------------------------ folders

def folder_html(name: str, entries: list[tuple[str, bool]], more: int, meta: list[str]) -> str:
    title = f'<h1 class="title">{esc(name)}</h1>'
    subtitle = f'<p class="subtitle">{esc(" · ".join(meta))}</p>'
    rows = "".join(
        f'<tr><td>{esc(entry)}</td>'
        f'<td>{"Folder" if is_dir else "File"}</td></tr>'
        for entry, is_dir in entries
    )
    table = ('<table class="files"><tr><th>Name</th><th>Type</th></tr>'
             + rows + "</table>")
    if more:
        table += f'<p class="note">… and {more} more</p>'
    return title + subtitle + table


# ------------------------------------------------------------------ torrent (.torrent)
def _human_size(n: int) -> str:
    for unit, f in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= f:
            return f"{n / f:.1f} {unit}"
    return f"{n} B"


def _bdecode(data: bytes):
    """Minimal bencode decoder (dict/list/int/bytes)."""
    def parse(i):
        if data[i:i + 1] == b"i":
            j = data.index(b"e", i)
            return int(data[i + 1:j]), j + 1
        if data[i:i + 1] == b"l":
            out, i = [], i + 1
            while data[i:i + 1] != b"e":
                v, i = parse(i)
                out.append(v)
            return out, i + 1
        if data[i:i + 1] == b"d":
            out, i = {}, i + 1
            while data[i:i + 1] != b"e":
                k, i = parse(i)
                v, i = parse(i)
                out[k] = v
            return out, i + 1
        # string
        j = data.index(b":", i)
        n = int(data[i:j])
        start = j + 1
        return data[start:start + n], start + n
    value, _ = parse(0)
    return value


def torrent_html(path: str, limit: int = MAX_SNIPPET) -> str:
    try:
        raw = open(path, "rb").read()
        info = _bdecode(raw)
    except Exception:
        return ""
    if not isinstance(info, dict):
        return ""
    meta = info.get(b"info", {}) if isinstance(info.get(b"info"), dict) else {}
    name = meta.get(b"name", b"").decode("utf-8", "replace")
    piece_length = meta.get(b"piece length", 0)
    files = meta.get(b"files")
    if isinstance(files, list):
        file_rows = []
        total = 0
        for f in files:
            parts = [p.decode("utf-8", "replace") for p in f.get(b"path", [])]
            length = int(f.get(b"length", 0))
            total += length
            file_rows.append((os.path.join(*parts) if parts else "", length))
    else:
        length = int(meta.get(b"length", 0))
        total = length
        file_rows = [(name, length)] if name else []
    announce = info.get(b"announce")
    trackers = []
    if isinstance(announce, (bytes, bytearray)):
        trackers.append(announce.decode("utf-8", "replace"))
    al = info.get(b"announce-list")
    if isinstance(al, list):
        for tier in al:
            if isinstance(tier, list):
                for u in tier:
                    if isinstance(u, (bytes, bytearray)):
                        trackers.append(u.decode("utf-8", "replace"))
    created_by = info.get(b"created by")
    comment = info.get(b"comment")
    rows = [["Name", name or os.path.basename(path)]]
    rows.append(["Total size", _human_size(total)])
    rows.append(["Files", str(len(file_rows))])
    if piece_length:
        rows.append(["Piece length", _human_size(int(piece_length))])
    if trackers:
        rows.append(["Tracker", trackers[0]])
    if created_by:
        rows.append(["Created by", created_by.decode("utf-8", "replace")])
    if comment:
        rows.append(["Comment", comment.decode("utf-8", "replace")[:200]])
    html = _title_block(path, "BitTorrent file") + _kv_table(rows)
    if file_rows:
        listing = [["#", "File", "Size"]]
        for i, (fp, sz) in enumerate(file_rows[:MAX_TABLE_ROWS], 1):
            listing.append([str(i), fp, _human_size(sz)])
        html += _table_html(listing)
    return html

def _language_label(ext: str) -> str:
    return _LANGUAGE_LABELS.get(ext, f"{ext.upper()} file" if ext else "Text document")


# ------------------------------------------------------------------ source highlighting
#
# A dependency-free tokenizer for the preview's code view.  The reference behaviour (Raycast's
# Quick Look) runs real syntax highlighting through tree-sitter (`highlight_code_packed`,
# `code-diff`, WASM `highlight`); this carries the same user-visible idea — comments, strings,
# numbers, keywords and (for JSON/CSS) the structural names — with a line-safe regex engine,
# so the preview never needs a native module or a WASM build.

_CODE_KEYWORDS: dict[str, frozenset[str]] = {
    "python": frozenset(
        "def class return if elif else for while import from as with try except finally raise pass "
        "break continue in is not and or lambda None True False global nonlocal async await yield "
        "assert del print self cls super type isinstance Exception".split()),
    "js": frozenset(
        "const let var function return if else for while do switch case break continue new try catch "
        "finally throw typeof instanceof in of this super class extends async await yield static get "
        "set interface type enum implements public private protected readonly abstract namespace declare "
        "keyof is infer never unknown any string number boolean void object null undefined true false "
        "delete export default from import".split()),
    "json": frozenset(),
    "css": frozenset(),
    "sql": frozenset("select from where insert into update delete create table alter drop index "
                     "join left right inner outer full outer on as and or not null default primary key "
                     "foreign references unique cascade restrict check identity key index".split()),
    "shell": frozenset("if then else elif fi for in do done case esac function return exit echo "
                       "export local read echo shift eval source set unset cd ls cat grep awk sed cp mv rm "
                       "chmod sh bash zsh dash".split()),
    "tex": frozenset("documentclass begin end if fi for while newif newcommand def command "
                     "section subsection subsubsection paragraph textbf textit center".split()),
    "generic": frozenset(),
}
_CODE_FAMILIES = {
    "py": "python", "pyw": "python", "pyi": "python", "r": "python",
    "js": "js", "jsx": "js", "mjs": "js", "cjs": "js", "ts": "js", "tsx": "js", "mjs": "js",
    "css": "css", "scss": "css", "sass": "css", "less": "css",
    "json": "json", "jsonl": "json", "ndjson": "json", "geojson": "json", "jsonc": "json",
    "html": "generic", "htm": "generic", "xhtml": "generic", "xml": "generic", "svg": "generic",
    "plist": "json", "yaml": "generic", "yml": "generic", "toml": "generic",
    "sql": "sql", "sh": "shell", "bash": "shell", "zsh": "shell", "bat": "generic", "ps1": "shell",
    "tex": "tex", "latex": "tex", "graphql": "generic", "gql": "generic",
}


def _code_family(ext: str) -> str:
    return _CODE_FAMILIES.get((ext or "").lower(), "generic")


def _code_comment(ext: str) -> str:
    """The line/block-comment opener that belongs to this language family (the `#` of Python is not
    the `#` of CSS, and neither is the `--` of SQL)."""
    e = (ext or "").lower()
    if e in ("css", "scss", "sass", "less"):
        return r"/\*[\s\S]*?\*/"
    if e in ("tex", "latex"):
        return r"%[^\n]*"
    if e in ("sql",):
        return r"--[^\n]*"
    return r"#[^\n]*|--[^\n]*|//[^\n]*|/\*[\s\S]*?\*/|<!--[\s\S]*?-->"


def _highlight_code(text: str, ext: str = "") -> str:
    """Tokenised source -> HTML, escaped and wrapped in spans per token kind.

    The Rust core does the same walk when it is built (`core/native.py`); the regex
    below is the reference it must match, and the fallback everywhere it isn't.
    """
    family = _code_family(ext)
    keywords = _CODE_KEYWORDS[family]
    from . import native
    fast = native.highlight_code(text, (ext or "").lower(), family, " ".join(sorted(keywords)))
    if fast is not None:
        return fast
    token_re = re.compile(
        r"(?P<comment>" + _code_comment(ext) + r")"
        r"|(?P<string>\"\"\"[\s\S]*?\"\"\"|'''[\s\S]*?'''|\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)"
        r"|(?P<number>\b\d[\d_]*(?:\.\d+)?\b)"
        r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)",
        re.DOTALL,
    )
    out: list[str] = []
    pos = 0
    for m in token_re.finditer(text):
        out.append(esc(text[pos:m.start()]))
        kind = "i"
        if m.group("string") is not None:
            # JSON keys are quoted and sit directly in front of a colon; CSS property names too.
            after = text[m.end():m.end() + 4].lstrip()
            kind = "k" if family in ("json", "css") and after.startswith(":") else "s"
        elif m.group("comment") is not None:
            kind = "c"
        elif m.group("number") is not None:
            kind = "n"
        elif m.group("ident") is not None and m.group("ident").lower() in keywords:
            kind = "k"
        out.append(f'<span class="tok-{kind}">')
        out.append(esc(m.group(0)))
        out.append("</span>")
        pos = m.end()
    out.append(esc(text[pos:]))
    return "".join(out)


def _code_html(text: str, ext: str = "") -> str:
    lines = text.splitlines()
    if len(lines) > MAX_CODE_LINES:
        text = "\n".join(lines[:MAX_CODE_LINES]) + "\n…"
    return f'<pre class="code">{_highlight_code(text, ext)}</pre>'


# ------------------------------------------------------------------ gpx (.gpx)
def _haversine(lat1, lon1, lat2, lon2):
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def gpx_html(path: str, limit: int = MAX_SNIPPET) -> str:
    try:
        import xml.etree.ElementTree as ET
        tree = ET.parse(path)
    except Exception:
        return ""
    root = tree.getroot()
    ns = ""
    if "}" in root.tag:
        ns = root.tag.split("}")[0] + "}"
    name = ""
    desc = ""
    meta = root.find(f"{ns}metadata")
    if meta is not None:
        n = meta.find(f"{ns}name")
        if n is not None and n.text:
            name = n.text.strip()
    trk = root.find(f"{ns}trk")
    if trk is not None:
        tn = trk.find(f"{ns}name")
        if tn is not None and tn.text:
            name = name or tn.text.strip()
        td = trk.find(f"{ns}desc")
        if td is not None and td.text:
            desc = td.text.strip()
    pts = []
    for trkpt in root.iter(f"{ns}trkpt"):
        try:
            lat = float(trkpt.get("lat"))
            lon = float(trkpt.get("lon"))
        except (TypeError, ValueError):
            continue
        ele = None
        e = trkpt.find(f"{ns}ele")
        if e is not None and e.text:
            try:
                ele = float(e.text)
            except ValueError:
                ele = None
        pts.append((lat, lon, ele))
    dist = 0.0
    for a, b in zip(pts, pts[1:]):
        dist += _haversine(a[0], a[1], b[0], b[1])
    eles = [p[2] for p in pts if p[2] is not None]
    wpts = list(root.iter(f"{ns}wpt"))
    rows = [["Name", name or os.path.basename(path)]]
    if desc:
        rows.append(["Description", desc[:200]])
    rows.append(["Track points", str(len(pts))])
    rows.append(["Distance", f"{dist / 1000:.2f} km" if dist >= 1000 else f"{dist:.0f} m"])
    if eles:
        rows.append(["Elevation", f"{min(eles):.0f} – {max(eles):.0f} m"])
        ascent = sum(max(0.0, b - a) for a, b in zip(eles, eles[1:]))
        rows.append(["Ascent", f"{ascent:.0f} m"])
    rows.append(["Waypoints", str(len(wpts))])
    return _title_block(path, "GPX track") + _kv_table(rows)



def render_text_html(path: str, text: str, *, limit: int = MAX_SNIPPET) -> str:
    """Turn already-read text into a light, document-style HTML body."""
    ext = ext_of(path)
    if len(text) > limit:
        text = text[:limit] + "\n…"
    images = local_image_reader(os.path.dirname(path) or ".")
    if ext in MARKDOWN_EXTS:
        return _markdown_html(text, fallback_title=_stem(path), images=images)
    if ext in HTML_EXTS:
        return _html_body(text, fallback_title=_stem(path), images=images, keep_images=True)
    if ext in CSV_EXTS:
        body = _delimited_html(text, "\t" if ext == "tsv" else ",")
        return _title_block(path, _language_label(ext)) + body
    if ext == "ipynb":
        return _title_block(path, "Jupyter notebook") + _ipynb_html(text, images)
    if ext == "eml":
        return _email_html(text)
    if ext in ("vcf", "vcard"):
        return _vcard_html(text) or (_title_block(path, "Contact file") + _prose_html(text))
    if ext == "ics":
        return _ics_html(text) or (_title_block(path, "Calendar file") + _code_html(text, ext))
    if ext in SUBTITLE_EXTS:
        return _title_block(path, _language_label(ext)) + _subtitles_html(text)
    if ext in JSON_EXTS:
        return _title_block(path, _language_label(ext)) + _code_html(_pretty_json(text), ext)
    if ext in XML_EXTS:
        return _title_block(path, _language_label(ext)) + _code_html(_pretty_xml(text), ext)
    if ext in CODE_EXTS or ext in CONFIG_EXTS:
        return _title_block(path, _language_label(ext)) + _code_html(text, ext)
    return _title_block(path, "Text document") + _prose_html(text)


def read_any_text(path: str, limit: int = 400_000) -> str | None:
    """Read a file as text even when its extension is unknown, or None if it looks binary."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(limit)
    except OSError:
        return None
    if not raw:
        return ""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    sample = raw[:8192]
    if b"\x00" in sample:
        return None
    printable = sum(1 for byte in sample if byte in (9, 10, 13) or 32 <= byte < 127 or byte >= 128)
    if printable / len(sample) < 0.85:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")
