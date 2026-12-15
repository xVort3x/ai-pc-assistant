"""Google Translate as the translator's engine — no Qt, network only.

Two ways in, in this order:

  * the free `translate.googleapis.com` endpoint the web page itself calls (no key, no
    quota account). It is not a published API, so it can change or rate-limit; a failure
    raises `TranslateError` and the panel offers the alternatives it has.
  * the official Cloud Translation v2 endpoint once a key is set in Settings -> AI.

Both return `(translated_text, detected_source_code)` so the panel can show what Google
decided the source language was when the user left it on "Detect language".
"""
from __future__ import annotations

import html
import json
import urllib.error
import urllib.parse
import urllib.request

FREE_ENDPOINT = "https://translate.googleapis.com/translate_a/single"
CLOUD_ENDPOINT = "https://translation.googleapis.com/language/translate/v2"
TIMEOUT = 8
# The free endpoint answers a bare user agent with 403; the browser string is what makes it
# behave. Any client that pretends to be the web page needs it.
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


class TranslateError(RuntimeError):
    """Google did not answer, or answered with something this could not read."""


def _get(url: str, data: bytes | None = None) -> dict | list:
    req = urllib.request.Request(url, data=data, headers={
        "User-Agent": _UA, "Accept": "application/json",
        **({"Content-Type": "application/json"} if data else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise TranslateError(f"Google Translate refused the request ({e.code})") from e
    except urllib.error.URLError as e:
        raise TranslateError("Google Translate is unreachable — check the connection") from e
    except (TimeoutError, OSError) as e:
        raise TranslateError("Google Translate timed out") from e
    except ValueError as e:
        raise TranslateError("Google Translate sent something unreadable") from e


def free(text: str, target: str, source: str = "auto") -> tuple[str, str]:
    """The free endpoint. `source` is a language code or "auto"."""
    query = urllib.parse.urlencode({"client": "gtx", "sl": source or "auto", "tl": target,
                                    "dt": "t", "q": text})
    data = _get(f"{FREE_ENDPOINT}?{query}")
    # [[["Hola","Hello",null,null,10]],null,"en",...] — the translation is one entry per
    # sentence, so they are joined rather than taking the first.
    try:
        pieces = [seg[0] for seg in data[0] if seg and seg[0]]
        detected = data[2] if len(data) > 2 and isinstance(data[2], str) else ""
    except (TypeError, IndexError, KeyError) as e:
        raise TranslateError("Google Translate sent something unreadable") from e
    if not pieces:
        raise TranslateError("Google Translate had nothing to say")
    return "".join(pieces), detected


def cloud(text: str, target: str, source: str = "auto", key: str = "") -> tuple[str, str]:
    """Official Cloud Translation v2 — needs a key from Settings -> AI."""
    body = json.dumps({"q": [text], "target": target, "format": "text",
                       **({"source": source} if source and source != "auto" else {})}).encode()
    data = _get(f"{CLOUD_ENDPOINT}?key={urllib.parse.quote(key)}", body)
    try:
        t = data["data"]["translations"][0]
        return html.unescape(t["translatedText"]), t.get("detectedSourceLanguage", "")
    except (TypeError, IndexError, KeyError) as e:
        raise TranslateError("Google Translate sent something unreadable") from e


def translate(text: str, target: str, source: str = "auto", key: str = "") -> tuple[str, str]:
    """Translate `text` into `target`. A Cloud key is used when one is set."""
    text = (text or "").strip()
    if not text:
        return "", ""
    if not target:
        raise TranslateError("Pick a language to translate into")
    if key.strip():
        return cloud(text, target, source, key.strip())
    return free(text, target, source)
