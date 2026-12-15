//! The hot inner loops of AI PC Assistant, callable from Python through ctypes.
//!
//! The Python side keeps the language tables (one source of truth); this library only
//! runs the loop. `hl_code` is the code-view tokenizer: it walks the text once, finds
//! comments / strings / numbers / identifiers exactly like `docpreview._highlight_code`
//! does with a regex, and writes the escaped, span-wrapped HTML.
//!
//! The ABI is deliberately plain C: no Rust allocator crosses the boundary, and the
//! caller owns the output buffer.

use std::slice;

/// HTML-escape one slice the way `html.escape(text, quote=False)` does.
fn esc_into(out: &mut String, text: &str) {
    for c in text.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            other => out.push(other),
        }
    }
}

fn line_end(s: &str, from: usize) -> usize {
    match s[from..].find('\n') {
        Some(n) => from + n,
        None => s.len(),
    }
}

fn block_end(s: &str, from: usize, close: &str) -> Option<usize> {
    s[from..].find(close).map(|n| from + n + close.len())
}

/// The end of a comment starting at `i`, or None when no comment starts here.
fn comment_end(s: &str, i: usize, ext: &str) -> Option<usize> {
    let rest = &s[i..];
    match ext {
        "css" | "scss" | "sass" | "less" => {
            rest.strip_prefix("/*").and_then(|_| block_end(s, i + 2, "*/"))
        }
        "tex" | "latex" => rest.strip_prefix('%').map(|_| line_end(s, i)),
        "sql" => rest.strip_prefix("--").map(|_| line_end(s, i)),
        _ => {
            if rest.starts_with('#') || rest.starts_with("--") || rest.starts_with("//") {
                Some(line_end(s, i))
            } else if rest.starts_with("/*") {
                block_end(s, i + 2, "*/")
            } else if rest.starts_with("<!--") {
                block_end(s, i + 4, "-->")
            } else {
                None
            }
        }
    }
}

/// The end of a quoted run starting at `i`, where `quote` is one byte.
fn quoted_end(s: &str, i: usize, quote: char, stop_at_newline: bool) -> Option<usize> {
    let bytes = s.as_bytes();
    let mut j = i + quote.len_utf8();
    while j < bytes.len() {
        let b = bytes[j];
        if b == b'\\' {
            // \. in the regex: the escaped char must exist and (for the line-bound
            // variants) not be a newline.
            let next = *bytes.get(j + 1)?;
            if stop_at_newline && next == b'\n' {
                return None;
            }
            j += 2;
            continue;
        }
        if b == quote as u8 {
            return Some(j + 1);
        }
        if stop_at_newline && b == b'\n' {
            return None;
        }
        j += 1;
    }
    None
}

/// The end of a string starting at `i`, or None.
fn string_end(s: &str, i: usize) -> Option<usize> {
    let rest = &s[i..];
    for triple in ["\"\"\"", "'''"] {
        if rest.starts_with(triple) {
            if let Some(end) = block_end(s, i + 3, triple) {
                return Some(end);
            }
            // Unterminated triple: the regex falls through to the single-quote rule,
            // which can still match "" or '' at this position.
        }
    }
    if rest.starts_with('"') {
        return quoted_end(s, i, '"', true);
    }
    if rest.starts_with('\'') {
        return quoted_end(s, i, '\'', true);
    }
    if rest.starts_with('`') {
        return quoted_end(s, i, '`', false);
    }
    None
}

fn is_word(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_'
}

fn number_end(s: &str, i: usize) -> Option<usize> {
    let bytes = s.as_bytes();
    if i > 0 && is_word(bytes[i - 1]) {
        return None; // \b before the first digit
    }
    let mut j = i;
    while j < bytes.len() && (bytes[j].is_ascii_digit() || bytes[j] == b'_') {
        j += 1;
    }
    let int_end = j;
    if j + 1 < bytes.len() && bytes[j] == b'.' && bytes[j + 1].is_ascii_digit() {
        j += 1;
        while j < bytes.len() && bytes[j].is_ascii_digit() {
            j += 1;
        }
        if j >= bytes.len() || !is_word(bytes[j]) {
            return Some(j);
        }
        // The regex backtracks the optional fraction: "3.8x" is the number "3".
        j = int_end;
    }
    if j < bytes.len() && is_word(bytes[j]) {
        return None; // \b after the last digit
    }
    Some(j)
}

fn ident_end(s: &str, i: usize) -> usize {
    let bytes = s.as_bytes();
    let mut j = i + 1;
    while j < bytes.len() && is_word(bytes[j]) {
        j += 1;
    }
    j
}

/// Tokenize `text` and write the HTML into `out`, returning the number of bytes written,
/// or the needed capacity when `out` is too small (then nothing is written).
fn highlight(text: &str, ext: &str, family: &str, keywords: &[&str], out: &mut String) -> usize {
    let json_or_css = family == "json" || family == "css";
    let bytes = text.as_bytes();
    let mut i = 0;
    let mut plain = 0;
    while i < bytes.len() {
        let start = i;
        let mut kind = "";
        let mut is_string = false;
        let mut end = i;
        if let Some(e) = comment_end(text, i, ext) {
            end = e;
            kind = "c";
        } else if let Some(e) = string_end(text, i) {
            end = e;
            kind = "s";
            is_string = true;
        } else if bytes[i].is_ascii_digit() {
            if let Some(e) = number_end(text, i) {
                end = e;
                kind = "n";
            }
        } else if bytes[i].is_ascii_alphabetic() || bytes[i] == b'_' {
            end = ident_end(text, i);
            let word = text[start..end].to_lowercase();
            kind = if keywords.iter().any(|k| *k == word) { "k" } else { "i" };
        }
        if end == start {
            // Nothing matched here: one character of plain text.
            i += text[i..].chars().next().map(char::len_utf8).unwrap_or(1);
            continue;
        }
        if is_string && json_or_css {
            // A quoted key sits right in front of a colon (JSON) or is a CSS property.
            let after: String = text[end..].chars().take(4).collect();
            if after.trim_start().starts_with(':') {
                kind = "k";
            }
        }
        esc_into(out, &text[plain..start]);
        out.push_str("<span class=\"tok-");
        out.push_str(kind);
        out.push_str("\">");
        esc_into(out, &text[start..end]);
        out.push_str("</span>");
        i = end;
        plain = end;
    }
    esc_into(out, &text[plain..]);
    out.len()
}

/// `hl_code(text, ext, family, keywords, out, cap) -> needed length`
///
/// `keywords` is space-separated. When `out` is null or `cap` is too small nothing is
/// written and the required size is returned, so the caller can retry with a bigger buffer.
///
/// # Safety
/// Every pointer must be valid for its stated length; `out` must be writable for `cap` bytes.
#[no_mangle]
pub unsafe extern "C" fn hl_code(
    text: *const u8, text_len: usize,
    ext: *const u8, ext_len: usize,
    family: *const u8, family_len: usize,
    keywords: *const u8, keywords_len: usize,
    out: *mut u8, cap: usize,
) -> usize {
    if text.is_null() {
        return 0;
    }
    let text = match std::str::from_utf8(slice::from_raw_parts(text, text_len)) {
        Ok(t) => t,
        Err(_) => return 0,
    };
    let ext = std::str::from_utf8(slice::from_raw_parts(ext, ext_len)).unwrap_or("");
    let family = std::str::from_utf8(slice::from_raw_parts(family, family_len)).unwrap_or("generic");
    let keywords = std::str::from_utf8(slice::from_raw_parts(keywords, keywords_len)).unwrap_or("");
    let words: Vec<&str> = keywords.split_whitespace().collect();

    let mut rendered = String::with_capacity(text.len() + text.len() / 4);
    let needed = highlight(text, ext, family, &words, &mut rendered);
    if !out.is_null() && cap >= needed {
        std::ptr::copy_nonoverlapping(rendered.as_ptr(), out, needed);
    }
    needed
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(text: &str, ext: &str, family: &str, keywords: &str) -> String {
        let mut out = String::new();
        highlight(text, ext, family, &keywords.split_whitespace().collect::<Vec<_>>(), &mut out);
        out
    }

    #[test]
    fn keywords_comments_and_strings() {
        assert_eq!(
            run("def f(): # hi\n  return \"x\"", "py", "python", "def return"),
            "<span class=\"tok-k\">def</span> <span class=\"tok-i\">f</span>(): \
             <span class=\"tok-c\"># hi</span>\n  \
             <span class=\"tok-k\">return</span> <span class=\"tok-s\">\"x\"</span>"
        );
    }

    #[test]
    fn json_keys_are_keywords() {
        assert_eq!(run("{\"a\": 1}", "json", "json", ""),
                   "{<span class=\"tok-k\">\"a\"</span>: <span class=\"tok-n\">1</span>}");
    }

    #[test]
    fn a_trailing_letter_backtracks_the_fraction() {
        // "3.8x": the boundary after 8 fails, so the regex keeps just "3".
        assert_eq!(run("3.8x slower", "md", "generic", ""),
                   "<span class=\"tok-n\">3</span>.8<span class=\"tok-i\">x</span> \
                    <span class=\"tok-i\">slower</span>");
    }

    #[test]
    fn escapes_html() {
        assert_eq!(run("< & >", "txt", "generic", ""), "&lt; &amp; &gt;");
    }
}
